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
