import logging
import re
import secrets
import time

logger = logging.getLogger('contest.request')
_SAFE_REQ_ID = re.compile(r'^[A-Za-z0-9_-]{1,48}$')


class OperationalMiddleware:
    """Assigns X-Request-ID, prevents proxy caching of dynamic APIs, and emits structured logs."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        raw_id = request.META.get('HTTP_X_REQUEST_ID', '')
        req_id = raw_id if _SAFE_REQ_ID.match(raw_id) else ('req-' + secrets.token_hex(6))
        request.request_id = req_id
        t0 = time.monotonic()
        response = self.get_response(request)
        duration_ms = int((time.monotonic() - t0) * 1000)

        response['X-Request-ID'] = req_id
        if request.path.startswith(('/api/', '/dashboard/')):
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
            response['Pragma'] = 'no-cache'

        if request.path.startswith(('/api/', '/dashboard/')) and request.path != '/api/health':
            team_id = request.session.get('team_id') if hasattr(request, 'session') else None
            logger.info(
                'request_id=%s method=%s path=%s status=%s duration_ms=%d team_id=%s',
                req_id, request.method, request.path, response.status_code, duration_ms,
                team_id if team_id is not None else '-',
            )
        return response
