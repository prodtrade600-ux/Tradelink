"""
Management command: embed_digital_gigs
======================================
Computes or queues sentence-transformer embeddings + DigitalMatchScore rows
for DigitalGigs.

Usage:
    python manage.py embed_digital_gigs [--only-missing] [--limit N] [--all-statuses] [--sync]
"""

from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = 'Compute or queue AI embeddings and match scores for DigitalGigs.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--only-missing',
            action='store_true',
            help='Only process gigs without a text_embedding yet.',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=None,
            help='Maximum number of gigs to process.',
        )
        parser.add_argument(
            '--all-statuses',
            action='store_true',
            help='Include non-ACTIVE gigs too.',
        )
        parser.add_argument(
            '--sync',
            action='store_true',
            help='Run batched encoding + match scoring synchronously instead of queuing Celery.',
        )

    def handle(self, *args, **options):
        from digital_skills.models import DigitalGig, DigitalWorkerProfile
        from digital_skills.service.matching_service import (
            compute_digital_matches_for_gig,
            compute_digital_matches_for_worker,
        )
        from digital_skills.tasks import compute_digital_gig_embedding_task
        from jobs.service.text_encoder import text_encoder

        qs = DigitalGig.objects.select_related('category').prefetch_related('required_sub_skills')
        if not options['all_statuses']:
            qs = qs.filter(status=DigitalGig.Status.ACTIVE)
        if options['only_missing']:
            qs = qs.filter(text_embedding__isnull=True)
        if options['limit']:
            qs = qs[:options['limit']]

        if options['sync']:
            gigs = list(qs)
            self.stdout.write(f'Encoding {len(gigs)} digital gig(s) synchronously in batches...')
            self.stdout.flush()
            texts = [g.get_ai_input_text() for g in gigs]
            valid_pairs = [(g, t) for g, t in zip(gigs, texts) if t.strip()]
            batch_size = 32
            now = timezone.now()
            embedded = 0

            for start in range(0, len(valid_pairs), batch_size):
                chunk = valid_pairs[start:start + batch_size]
                vecs = text_encoder.encode_batch([t for _, t in chunk])
                to_update = []
                for (gig, _), vec in zip(chunk, vecs):
                    gig.text_embedding = vec
                    gig.text_embedding_updated = now
                    to_update.append(gig)
                DigitalGig.objects.bulk_update(
                    to_update, ['text_embedding', 'text_embedding_updated']
                )
                embedded += len(to_update)
                self.stdout.write(f'  Encoded {embedded}/{len(valid_pairs)} gigs...')
                self.stdout.flush()

            active_valid = [g for g, _ in valid_pairs if g.status == DigitalGig.Status.ACTIVE]
            worker_ids = list(
                DigitalWorkerProfile.objects.filter(
                    text_embedding__isnull=False
                ).values_list('id', flat=True)
            )
            match_rows = 0
            if worker_ids and len(worker_ids) <= len(active_valid):
                self.stdout.write(
                    f'Computing match scores across {len(worker_ids)} embedded worker(s)...'
                )
                self.stdout.flush()
                for wid in worker_ids:
                    match_rows += compute_digital_matches_for_worker(str(wid))
            elif active_valid:
                for gig in active_valid:
                    match_rows += compute_digital_matches_for_gig(str(gig.pk))

            self.stdout.write(self.style.SUCCESS(
                f'Done — embedded {embedded} gig(s), wrote {match_rows} match row(s).'
            ))
            self.stdout.flush()
            return

        ids = [str(pk) for pk in qs.values_list('id', flat=True)]
        self.stdout.write(f'Queuing embedding tasks for {len(ids)} digital gig(s)...')
        for gid in ids:
            compute_digital_gig_embedding_task.delay(gid)

        self.stdout.write(self.style.SUCCESS(
            f'Done — {len(ids)} task(s) queued. Watch Celery worker logs for progress.'
        ))
