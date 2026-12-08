"""Nonstandard PQ events: Stroma crypto with Monstr relay/storage compatibility."""
from functools import lru_cache
import json
import os
import re

from monstr.event.event import Event
from stroma import Event as StromaEvent
from stroma import sign_pq_event, validate_signed_event
from stroma.pq import PQBackend
from stroma.event_algorithms import ALGORITHMS, select_algorithm, validate_signature_shape


@lru_cache(maxsize=len(ALGORITHMS) - 1)
def get_backend(algorithm="ML-DSA-44"):
    return PQBackend(os.environ.get("PQRELAY_LIBOQS_PATH", "/usr/local/lib/liboqs.so"), algorithm=algorithm)


def _hex(value, size):
    return isinstance(value, str) and len(value) == size * 2 and re.fullmatch(r"[0-9a-f]+", value) is not None


def validate_shape(data):
    if not isinstance(data, dict):
        raise ValueError("event must be an object")
    if not _hex(data.get("id"), 32):
        raise ValueError("invalid event id")
    algorithm = validate_signature_shape(data.get("pubkey"), data.get("sig"), data.get("tags"))
    for field in ("created_at", "kind"):
        if not isinstance(data.get(field), int) or isinstance(data[field], bool) or not 0 <= data[field] <= 2**63 - 1:
            raise ValueError(f"invalid {field}")
    if data['kind'] > 65535:
        raise ValueError('kind must be from 0 through 65535')
    if not isinstance(data.get("content"), str):
        raise ValueError("content must be a string")
    tags = data.get("tags")
    if not isinstance(tags, list) or any(
        not isinstance(tag, list) or not tag or any(not isinstance(v, str) for v in tag)
        for tag in tags
    ):
        raise ValueError("tags must be arrays of strings")
    return algorithm


class PQEvent(Event):
    @property
    def sigalg(self):
        return select_algorithm(self.pub_key, self.data()['tags'])

    def _stroma_event(self):
        return StromaEvent.load(self.data())

    def sign(self, priv_key):
        if not isinstance(priv_key, str):
            raise ValueError("private key must be hex")
        event = self._stroma_event()
        if len(priv_key) == 64:
            event.sign(priv_key)
            self._pub_key, self._id, self._sig = event.pub_key, event.id, event.sig
        else:
            algorithm = select_algorithm(self.pub_key, self.data()['tags'])
            if algorithm == 'schnorr' or not _hex(priv_key, ALGORITHMS[algorithm].secret_bytes):
                raise ValueError("private key size must match selected PQ algorithm")
            signed = sign_pq_event(self.data(), public_key=self.pub_key,
                                  secret_key=bytes.fromhex(priv_key), backend=get_backend(algorithm))
            self._id, self._sig = signed['id'], signed['sig']

    def is_valid(self):
        try:
            data = self.data()
            algorithm = validate_shape(data)
            validate_signed_event(data, pq_backend=None if algorithm == 'schnorr' else get_backend(algorithm))
            return True
        except (TypeError, ValueError, RuntimeError):
            return False

    @staticmethod
    def load(event_data, validate=False):
        data = json.loads(event_data) if isinstance(event_data, str) else event_data
        validate_shape(data)
        event = PQEvent(id=data["id"], sig=data["sig"], kind=data["kind"],
                        content=data["content"], tags=data["tags"], pub_key=data["pubkey"],
                        created_at=data["created_at"])
        return event if not validate or event.is_valid() else None
