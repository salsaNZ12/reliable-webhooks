import hashlib
import hmac
import time


def sign(secret, timestamp, body):
    message = f"{timestamp}.".encode() + body
    return "sha256=" + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify(secret, timestamp, body, signature, tolerance=300):
    """For receivers: reject old timestamps and wrong signatures."""
    try:
        if abs(time.time() - int(timestamp)) > tolerance:
            return False
        return hmac.compare_digest(sign(secret, timestamp, body), signature)
    except (TypeError, ValueError):
        return False
