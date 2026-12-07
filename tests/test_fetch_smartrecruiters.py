from job_agent.discovery.fetch import normalize_url, parse_ats_url

SR_URL = (
    'https://jobs.smartrecruiters.com/JACOBSDOUWEEGBERTS/'
    '744000160186428-ai-automation-lead?utm_source=jackandjill'
)


def test_parse_smartrecruiters_url():
    assert parse_ats_url(SR_URL) == (
        'smartrecruiters', 'JACOBSDOUWEEGBERTS', '744000160186428'
    )


def test_normalize_smartrecruiters_url_drops_slug_and_tracking():
    assert normalize_url(SR_URL) == (
        'https://jobs.smartrecruiters.com/JACOBSDOUWEEGBERTS/744000160186428'
    )
