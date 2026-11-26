from rest_framework.throttling import AnonRateThrottle


class ApiAnonymousRateThrottle(AnonRateThrottle):
    def allow_request(self, request, view):
        allowed = super().allow_request(request, view)
        if self.rate is None or self.key is None:
            return allowed

        remaining = max(self.num_requests - len(self.history), 0)
        reset = int(self.history[-1] + self.duration) if self.history else int(
            self.now + self.duration
        )
        django_request = getattr(request, '_request', request)
        django_request.api_rate_limit_headers = {
            'X-RateLimit-Limit': str(self.num_requests),
            'X-RateLimit-Remaining': str(remaining),
            'X-RateLimit-Reset': str(reset),
        }
        return allowed
