"""
Management command: embed_digital_workers
=========================================
Computes or queues sentence-transformer embeddings + DigitalMatchScore rows
for DigitalWorkerProfiles.

Usage:
    python manage.py embed_digital_workers [--only-missing] [--limit N] [--sync]
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Compute or queue AI embeddings and match scores for DigitalWorkerProfiles.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--only-missing',
            action='store_true',
            help='Only process workers without a text_embedding yet.',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=None,
            help='Maximum number of profiles to process.',
        )
        parser.add_argument(
            '--sync',
            action='store_true',
            help='Run embedding + match scoring synchronously in-process instead of queuing Celery tasks.',
        )

    def handle(self, *args, **options):
        from digital_skills.models import DigitalWorkerProfile
        from digital_skills.service.matching_service import (
            compute_digital_matches_for_worker,
            compute_digital_worker_embedding,
            recompute_profile_completion,
        )
        from digital_skills.tasks import compute_digital_worker_embedding_task

        qs = DigitalWorkerProfile.objects.all()
        if options['only_missing']:
            qs = qs.filter(text_embedding__isnull=True)
        if options['limit']:
            qs = qs[:options['limit']]

        ids = [str(pk) for pk in qs.values_list('id', flat=True)]
        if options['sync']:
            self.stdout.write(f'Processing {len(ids)} digital worker profile(s) synchronously...')
            embedded = 0
            match_rows = 0
            for wid in ids:
                if compute_digital_worker_embedding(wid):
                    embedded += 1
                    recompute_profile_completion(wid)
                    match_rows += compute_digital_matches_for_worker(wid)
            self.stdout.write(self.style.SUCCESS(
                f'Done — embedded {embedded}/{len(ids)} worker(s), wrote {match_rows} match row(s).'
            ))
            return

        self.stdout.write(f'Queuing embedding tasks for {len(ids)} digital worker profile(s)...')
        for wid in ids:
            compute_digital_worker_embedding_task.delay(wid)

        self.stdout.write(self.style.SUCCESS(
            f'Done — {len(ids)} task(s) queued. Watch Celery worker logs for progress.'
        ))
