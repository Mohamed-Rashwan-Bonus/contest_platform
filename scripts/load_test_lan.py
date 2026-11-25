#!/usr/bin/env python3
"""Staged concurrent LAN load test for Contest Platform."""

import argparse
import concurrent.futures
import http.cookiejar
import json
import statistics
import time
import urllib.error
import urllib.request


def make_opener():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj)), cj


def req_json(opener, cj, base_url, path, data=None):
    url = base_url.rstrip('/') + path
    headers = {}
    body = None
    if data is not None:
        body = json.dumps(data).encode('utf-8')
        headers['Content-Type'] = 'application/json'
        for c in cj:
            if c.name == 'csrftoken':
                headers['X-CSRFToken'] = c.value
                break
    req = urllib.request.Request(url, data=body, headers=headers, method='POST' if data is not None else 'GET')
    t0 = time.monotonic()
    with opener.open(req, timeout=15) as resp:
        raw = resp.read().decode('utf-8')
        return resp.status, json.loads(raw) if raw else {}, (time.monotonic() - t0) * 1000.0


def simulate_team(base_url, code):
    latencies = []
    opener, cj = make_opener()
    # Fetch CSRF cookie
    with opener.open(base_url.rstrip('/') + '/', timeout=15) as r:
        r.read()
    st, d, ms = req_json(opener, cj, base_url, '/api/login', {'code': code})
    latencies.append(ms)
    assert st == 200 and d.get('ok'), f'login failed: {st} {d}'

    st, d, ms = req_json(opener, cj, base_url, '/api/start', {})
    latencies.append(ms)
    qs = d['questions']
    assert st == 200 and len(qs) > 0, f'start failed: {st} {d}'

    # Two incremental draft revision saves
    ans = {}
    revs = {}
    for rev_i, q in enumerate(qs[:4], 1):
        ans[str(q['id'])] = rev_i % 4
        revs[str(q['id'])] = rev_i
    st, d, ms = req_json(opener, cj, base_url, '/api/draft', {'answers': ans, 'revisions': revs})
    latencies.append(ms)
    assert st == 200 and d.get('ok'), f'draft 1 failed: {st} {d}'

    for q in qs[4:]:
        ans[str(q['id'])] = 1
        revs[str(q['id'])] = 1
    st, d, ms = req_json(opener, cj, base_url, '/api/draft', {'answers': ans, 'revisions': revs})
    latencies.append(ms)
    assert st == 200 and d.get('ok'), f'draft 2 failed: {st} {d}'

    # Final submission + idempotent retry
    st, d, ms = req_json(opener, cj, base_url, '/api/submit', {'answers': ans})
    latencies.append(ms)
    assert st == 200 and d.get('receipt'), f'submit failed: {st} {d}'
    receipt = d['receipt']

    st, d2, ms = req_json(opener, cj, base_url, '/api/submit', {'answers': ans})
    latencies.append(ms)
    assert st == 200 and d2.get('receipt') == receipt, f'idempotent retry mismatch: {d2}'
    return latencies


def ensure_local_codes(count):
    import os
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'contest.settings')
    import django
    django.setup()
    from django.utils import timezone
    from core.models import Config, Team
    from core.services import create_teams

    existing = list(Team.objects.filter(is_active=True).values_list('code', flat=True))
    if len(existing) < count:
        made = create_teams(count=count - len(existing))
        existing.extend(c for _, c in made)
    cfg = Config.get()
    if cfg.status != 'active' or not cfg.start_at:
        cfg.status = 'active'
        cfg.start_at = timezone.now()
        cfg.ended_at = None
        cfg.paused_at = None
        cfg.paused_seconds = 0
        cfg.save()
    return existing[:count]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--url', default='http://127.0.0.1:8000')
    p.add_argument('--codes-file', default='', help='Optional path to file with one team code per line')
    p.add_argument('--clients', type=int, default=100)
    args = p.parse_args()

    if args.codes_file:
        codes = [line.strip() for line in open(args.codes_file, encoding='utf-8') if line.strip()][:args.clients]
    else:
        codes = ensure_local_codes(args.clients)
    t0 = time.monotonic()
    all_ms = []
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(codes)) as pool:
        futs = {pool.submit(simulate_team, args.url, code): code for code in codes}
        for fut in concurrent.futures.as_completed(futs):
            try:
                all_ms.extend(fut.result())
            except Exception as exc:
                errors.append((futs[fut], str(exc)))
    elapsed = time.monotonic() - t0
    all_ms.sort()
    p50 = statistics.median(all_ms) if all_ms else 0
    p95 = all_ms[int(len(all_ms) * 0.95)] if all_ms else 0
    mx = all_ms[-1] if all_ms else 0
    print(f'clients={len(codes)} requests={len(all_ms)} errors={len(errors)} elapsed={elapsed:.2f}s '
          f'p50={p50:.1f}ms p95={p95:.1f}ms max={mx:.1f}ms')
    if errors:
        for code, err in errors[:10]:
            print(f'ERROR {code}: {err}')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
