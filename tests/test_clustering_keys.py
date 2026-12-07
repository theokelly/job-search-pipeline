from datetime import datetime, timezone

from job_agent.db import Job, job_id
from job_agent.clustering import cluster_key


def _job(company, title, location='Amsterdam'):
    return Job(
        id=job_id(company, title, location), source='test', company=company,
        title=title, location=location, url='https://example.com',
        description_raw='x' * 200,
        first_seen=datetime.now(timezone.utc).replace(tzinfo=None),
        last_seen=datetime.now(timezone.utc).replace(tzinfo=None),
    )


def test_company_variants_cluster_together():
    # The ING case (2026-12-07): LinkedIn says 'ING Nederland', the Workday
    # board says 'ING Bank Personeel BV' — one role, one cluster.
    a = _job('ING Nederland', 'Head of AI & Growth Intelligence')
    b = _job('ING Bank Personeel BV', 'Head of AI & Growth Intelligence')
    assert cluster_key(a) == cluster_key(b)


def test_html_entity_title_clusters_with_plain_title():
    a = _job('ING Bank Personeel BV', 'Head of AI &amp; Growth Intelligence')
    b = _job('ING Bank Personeel BV', 'Head of AI & Growth Intelligence')
    assert cluster_key(a) == cluster_key(b)


def test_legal_suffix_variants_cluster_together():
    a = _job('Acme B.V.', 'Head of AI')
    b = _job('Acme', 'Head of AI')
    assert cluster_key(a) == cluster_key(b)


def test_distinct_companies_stay_separate():
    a = _job('ING Nederland', 'Head of AI')
    b = _job('Rabobank', 'Head of AI')
    assert cluster_key(a) != cluster_key(b)


def test_same_company_different_titles_stay_separate():
    a = _job('ING Nederland', 'Head of AI')
    b = _job('ING Bank Personeel BV', 'Head of Data')
    assert cluster_key(a) != cluster_key(b)


def _sourced_job(company, title, source, jd_chars, location='Amsterdam'):
    job = _job(company, title, location)
    job.source = source
    job.description_raw = 'x' * jd_chars
    return job


def test_employer_copy_beats_marginally_longer_aggregator_copy():
    from job_agent.clustering import pick_canonical
    board = _sourced_job('ING Bank', 'Head of AI & Growth Intelligence', 'search_fanout', 7000)
    aggregator = _sourced_job('ING Nederland', 'Head of AI & Growth Intelligence', 'linkedin', 7100)
    assert pick_canonical([aggregator, board], {}) is board


def test_stub_board_copy_loses_to_full_aggregator_copy():
    from job_agent.clustering import pick_canonical
    stub = _sourced_job('Acme', 'Head of AI', 'greenhouse', 300)
    full = _sourced_job('Acme', 'Head of AI', 'linkedin', 7000)
    assert pick_canonical([stub, full], {}) is full


def test_longer_board_copy_still_wins_within_source_class():
    from job_agent.clustering import pick_canonical
    short = _sourced_job('Acme', 'Head of AI', 'greenhouse', 5000)
    long = _sourced_job('Acme', 'Head of AI', 'greenhouse', 8000)
    assert pick_canonical([short, long], {}) is long
