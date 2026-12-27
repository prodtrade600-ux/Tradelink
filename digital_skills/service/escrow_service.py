"""
digital_skills/service/escrow_service.py
========================================
Flutterwave milestone escrow logic for Digital Skilled Worker contracts.
Uses `tl_dms_` tx_ref prefix routed in FlutterwaveCallbackView & FlutterwaveWebhookView.
"""

import logging
import uuid
from decimal import Decimal

import requests
from django.utils import timezone

from billing.services import (
    FLW_BASE,
    FLW_TIMEOUT,
    _flw_headers,
    _safe_json,
    initialize_flutterwave_payment,
    verify_flutterwave_transaction,
)
from digital_skills.models import (
    DigitalContract,
    DigitalDispute,
    DigitalMilestone,
    DigitalWorkerBankAccount,
)
from jobs.models import Notification

logger = logging.getLogger(__name__)

PREFIX_DIGITAL_MILESTONE = 'tl_dms_'


def initialize_digital_milestone_payment(milestone_id: str, employer_email: str) -> dict:
    """Create a Flutterwave checkout link to fund a DigitalMilestone."""
    milestone = DigitalMilestone.objects.select_related('contract').filter(pk=milestone_id).first()
    if not milestone or milestone.status != DigitalMilestone.Status.UNFUNDED:
        return {}

    tx_ref = f'{PREFIX_DIGITAL_MILESTONE}{uuid.uuid4().hex[:22]}'
    init = initialize_flutterwave_payment(
        tx_ref=tx_ref,
        amount_ngn=milestone.amount,
        email=employer_email,
        title='TradeLink Digital Escrow',
        description=f'Funding digital milestone: {milestone.title}',
        meta={
            'milestone_id': str(milestone.pk),
            'contract_id': str(milestone.contract.pk),
            'type': 'digital_milestone_funding',
        },
    )
    if init.get('authorization_url'):
        milestone.flutterwave_payment_ref = tx_ref
        milestone.save(update_fields=['flutterwave_payment_ref', 'updated_at'])
    return init


def verify_digital_milestone_payment(tx_ref: str, transaction_id: str | None = None) -> bool:
    """Idempotently verify payment and mark DigitalMilestone FUNDED."""
    milestone = DigitalMilestone.objects.select_related(
        'contract__employer__user',
        'contract__worker__user',
    ).filter(flutterwave_payment_ref=tx_ref).first()
    if not milestone:
        logger.error('verify_digital_milestone_payment: no milestone for tx_ref=%s', tx_ref)
        return False

    if milestone.status != DigitalMilestone.Status.UNFUNDED:
        return True

    ok, _ = verify_flutterwave_transaction(tx_ref, milestone.amount, transaction_id=transaction_id)
    if not ok:
        return False

    fee, worker_amt = milestone.compute_payout()
    milestone.status = DigitalMilestone.Status.FUNDED
    milestone.funded_at = timezone.now()
    milestone.platform_fee_amount = fee
    milestone.worker_amount = worker_amt
    milestone.save(update_fields=[
        'status', 'funded_at', 'platform_fee_amount', 'worker_amount', 'updated_at',
    ])

    Notification.objects.create(
        user=milestone.contract.worker.user,
        notif_type=Notification.NotifType.ESCROW_FUNDED,
        title=f'Digital milestone funded: {milestone.title}',
        body=f'₦{milestone.amount:,.0f} is held securely in escrow. You can begin work now.',
        data={'digital_contract_id': str(milestone.contract.pk), 'milestone_id': str(milestone.pk)},
    )
    return True


def submit_digital_milestone(milestone_id: str, note: str = '') -> bool:
    milestone = DigitalMilestone.objects.select_related(
        'contract__employer__user', 'contract',
    ).filter(pk=milestone_id, status=DigitalMilestone.Status.FUNDED).first()
    if not milestone:
        return False

    milestone.status = DigitalMilestone.Status.IN_REVIEW
    milestone.submission_note = note
    milestone.submitted_at = timezone.now()
    milestone.save(update_fields=['status', 'submission_note', 'submitted_at', 'updated_at'])

    Notification.objects.create(
        user=milestone.contract.employer.user,
        notif_type=Notification.NotifType.ESCROW_SUBMITTED,
        title=f'Work submitted: {milestone.title}',
        body='Please review the delivery and approve to release funds from escrow.',
        data={'digital_contract_id': str(milestone.contract.pk), 'milestone_id': str(milestone.pk)},
    )
    return True


def approve_and_release_digital_milestone(milestone_id: str) -> tuple[bool, str]:
    """
    Approve milestone and initiate Flutterwave payout to the digital worker's NUBAN.
    Always deducts `contract.platform_fee_pct` (default 10%).
    """
    milestone = DigitalMilestone.objects.select_related(
        'contract__employer__user',
        'contract__worker__user',
    ).filter(
        pk=milestone_id,
        status__in=[DigitalMilestone.Status.IN_REVIEW, DigitalMilestone.Status.APPROVED],
    ).first()
    if not milestone:
        return False, 'Milestone is not ready for approval.'

    fee, worker_amt = milestone.compute_payout()
    milestone.status = DigitalMilestone.Status.APPROVED
    milestone.approved_at = milestone.approved_at or timezone.now()
    milestone.platform_fee_amount = fee
    milestone.worker_amount = worker_amt
    milestone.save(update_fields=[
        'status', 'approved_at', 'platform_fee_amount', 'worker_amount', 'updated_at',
    ])

    bank = DigitalWorkerBankAccount.objects.filter(worker=milestone.contract.worker).first()
    if not bank:
        return False, 'Worker has not added payout bank details yet. Milestone is approved and awaiting payout details.'

    payload = {
        'account_bank': bank.bank_code,
        'account_number': bank.account_number,
        'amount': float(worker_amt),
        'narration': f'TradeLink Digital Payout: {milestone.title[:40]}',
        'currency': 'NGN',
        'reference': f'tl_dms_pay_{uuid.uuid4().hex[:18]}',
    }
    try:
        resp = requests.post(
            f'{FLW_BASE}/transfers',
            json=payload,
            headers=_flw_headers(),
            timeout=FLW_TIMEOUT,
        )
        data = _safe_json(resp)
    except requests.RequestException:
        logger.exception('approve_and_release_digital_milestone transfer failed for %s', milestone_id)
        return False, 'Transfer request failed. Milestone remains APPROVED for retry.'

    if resp.ok and data.get('status') == 'success':
        transfer_id = str(data.get('data', {}).get('id', ''))
        milestone.flutterwave_transfer_ref = transfer_id or payload['reference']
        milestone.status = DigitalMilestone.Status.RELEASED
        milestone.released_at = timezone.now()
        milestone.save(update_fields=['flutterwave_transfer_ref', 'status', 'released_at', 'updated_at'])

        # If all milestones are released, mark contract completed
        contract = milestone.contract
        if not contract.milestones.exclude(
            status__in=[DigitalMilestone.Status.RELEASED, DigitalMilestone.Status.REFUNDED]
        ).exists():
            contract.status = DigitalContract.Status.COMPLETED
            contract.save(update_fields=['status', 'updated_at'])

        Notification.objects.create(
            user=contract.worker.user,
            notif_type=Notification.NotifType.ESCROW_RELEASED,
            title=f'Payout released: {milestone.title}',
            body=f'₦{worker_amt:,.2f} has been transferred to your bank account (after ₦{fee:,.2f} platform fee).',
            data={'digital_contract_id': str(contract.pk), 'milestone_id': str(milestone.pk)},
        )
        return True, f'Released ₦{worker_amt:,.2f} to {bank.account_name}.'

    err_msg = data.get('message') or 'Flutterwave transfer failed.'
    logger.error('Digital payout transfer failed for %s: %s', milestone_id, err_msg)
    return False, err_msg


def raise_digital_dispute(milestone_id: str, raised_by, reason: str) -> bool:
    milestone = DigitalMilestone.objects.select_related(
        'contract__employer__user', 'contract__worker__user',
    ).filter(
        pk=milestone_id,
        status__in=[DigitalMilestone.Status.FUNDED, DigitalMilestone.Status.IN_REVIEW],
    ).first()
    if not milestone or hasattr(milestone, 'dispute'):
        return False

    DigitalDispute.objects.create(
        milestone=milestone,
        raised_by=raised_by,
        reason=reason,
    )
    milestone.status = DigitalMilestone.Status.DISPUTED
    milestone.save(update_fields=['status', 'updated_at'])
    milestone.contract.status = DigitalContract.Status.DISPUTED
    milestone.contract.save(update_fields=['status', 'updated_at'])
    return True
