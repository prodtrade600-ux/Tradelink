"""
digital_skills/views_escrow.py
==============================
Views for Digital Gig milestone-based escrow contracts.
"""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from .models import (
    DigitalContract,
    DigitalMilestone,
    DigitalWorkerBankAccount,
)
from .service.escrow_service import (
    approve_and_release_digital_milestone,
    initialize_digital_milestone_payment,
    raise_digital_dispute,
    submit_digital_milestone,
)


def _owns_digital_contract(user, contract: DigitalContract) -> bool:
    if hasattr(user, 'employer_profile') and contract.employer_id == user.employer_profile.pk:
        return True
    if hasattr(user, 'digital_worker_profile') and contract.worker_id == user.digital_worker_profile.pk:
        return True
    return False


class DigitalContractListView(LoginRequiredMixin, View):
    template_name = 'digital_skills/escrow/contract_list.html'

    def get(self, request):
        user = request.user
        qs = DigitalContract.objects.select_related('gig', 'employer__user', 'worker__user').prefetch_related('milestones')
        if hasattr(user, 'employer_profile') and hasattr(user, 'digital_worker_profile'):
            contracts = (qs.filter(employer=user.employer_profile) | qs.filter(worker=user.digital_worker_profile)).distinct()
        elif hasattr(user, 'employer_profile'):
            contracts = qs.filter(employer=user.employer_profile)
        elif hasattr(user, 'digital_worker_profile'):
            contracts = qs.filter(worker=user.digital_worker_profile)
        else:
            contracts = DigitalContract.objects.none()

        return render(request, self.template_name, {'contracts': contracts.order_by('-created_at')})


class DigitalContractDetailView(LoginRequiredMixin, View):
    template_name = 'digital_skills/escrow/contract_detail.html'

    def get(self, request, pk):
        contract = get_object_or_404(
            DigitalContract.objects.select_related('gig', 'employer__user', 'worker__user').prefetch_related('milestones__dispute'),
            pk=pk,
        )
        if not _owns_digital_contract(request.user, contract):
            raise Http404
        is_employer = hasattr(request.user, 'employer_profile') and contract.employer_id == request.user.employer_profile.pk
        bank_account = DigitalWorkerBankAccount.objects.filter(worker=contract.worker).first()
        return render(request, self.template_name, {
            'contract': contract,
            'milestones': contract.milestones.order_by('display_order', 'created_at'),
            'is_employer': is_employer,
            'bank_account': bank_account,
        })


class DigitalMilestoneCreateView(LoginRequiredMixin, View):
    def post(self, request, contract_pk):
        contract = get_object_or_404(DigitalContract, pk=contract_pk)
        if not (hasattr(request.user, 'employer_profile') and contract.employer_id == request.user.employer_profile.pk):
            raise Http404

        title = request.POST.get('title', '').strip()
        description = request.POST.get('description', '').strip()
        raw_amount = request.POST.get('amount', '').strip()
        try:
            amount = Decimal(raw_amount)
            if amount <= 0:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            messages.error(request, 'Enter a valid positive milestone amount in NGN.')
            return redirect('digital:contract_detail', pk=contract.pk)

        if not title:
            messages.error(request, 'Milestone title is required.')
            return redirect('digital:contract_detail', pk=contract.pk)

        DigitalMilestone.objects.create(
            contract=contract,
            title=title[:200],
            description=description,
            amount=amount.quantize(Decimal('0.01')),
            display_order=contract.milestones.count(),
        )
        messages.success(request, 'Milestone added.')
        return redirect('digital:contract_detail', pk=contract.pk)


class DigitalMilestoneFundView(LoginRequiredMixin, View):
    def post(self, request, pk):
        ms = get_object_or_404(DigitalMilestone.objects.select_related('contract'), pk=pk)
        if not (hasattr(request.user, 'employer_profile') and ms.contract.employer_id == request.user.employer_profile.pk):
            raise Http404

        init = initialize_digital_milestone_payment(str(ms.pk), request.user.email)
        if not init.get('authorization_url'):
            messages.error(request, 'Could not initialize escrow payment. Please try again.')
            return redirect('digital:contract_detail', pk=ms.contract.pk)
        return redirect(init['authorization_url'])


class DigitalMilestoneSubmitView(LoginRequiredMixin, View):
    def post(self, request, pk):
        ms = get_object_or_404(DigitalMilestone.objects.select_related('contract'), pk=pk)
        if not (hasattr(request.user, 'digital_worker_profile') and ms.contract.worker_id == request.user.digital_worker_profile.pk):
            raise Http404

        note = request.POST.get('submission_note', '').strip()
        if submit_digital_milestone(str(ms.pk), note):
            messages.success(request, 'Work submitted for employer review.')
        else:
            messages.error(request, 'Milestone cannot be submitted right now.')
        return redirect('digital:contract_detail', pk=ms.contract.pk)


class DigitalMilestoneApproveView(LoginRequiredMixin, View):
    def post(self, request, pk):
        ms = get_object_or_404(DigitalMilestone.objects.select_related('contract'), pk=pk)
        if not (hasattr(request.user, 'employer_profile') and ms.contract.employer_id == request.user.employer_profile.pk):
            raise Http404

        ok, msg = approve_and_release_digital_milestone(str(ms.pk))
        if ok:
            messages.success(request, msg)
        else:
            messages.warning(request, msg)
        return redirect('digital:contract_detail', pk=ms.contract.pk)


class DigitalMilestoneDisputeView(LoginRequiredMixin, View):
    def post(self, request, pk):
        ms = get_object_or_404(DigitalMilestone.objects.select_related('contract'), pk=pk)
        if not _owns_digital_contract(request.user, ms.contract):
            raise Http404

        reason = request.POST.get('reason', '').strip()
        if not reason:
            messages.error(request, 'Please explain why you are opening a dispute.')
            return redirect('digital:contract_detail', pk=ms.contract.pk)

        if raise_digital_dispute(str(ms.pk), request.user, reason):
            messages.warning(request, 'Dispute opened. Our team will review it.')
        else:
            messages.error(request, 'A dispute cannot be opened for this milestone.')
        return redirect('digital:contract_detail', pk=ms.contract.pk)


class DigitalWorkerBankAccountView(LoginRequiredMixin, View):
    def post(self, request):
        if not hasattr(request.user, 'digital_worker_profile'):
            raise Http404
        account_name = request.POST.get('account_name', '').strip()
        account_number = request.POST.get('account_number', '').strip()
        bank_code = request.POST.get('bank_code', '').strip()
        bank_name = request.POST.get('bank_name', '').strip()
        next_url = request.POST.get('next') or 'digital:contract_list'

        if not (account_name and len(account_number) == 10 and account_number.isdigit() and bank_code and bank_name):
            messages.error(request, 'Please enter a valid 10-digit NUBAN account and bank details.')
            return redirect(next_url)

        DigitalWorkerBankAccount.objects.update_or_create(
            worker=request.user.digital_worker_profile,
            defaults={
                'account_name': account_name[:200],
                'account_number': account_number,
                'bank_code': bank_code[:10],
                'bank_name': bank_name[:120],
            },
        )
        messages.success(request, 'Payout bank account saved.')
        return redirect(next_url)
