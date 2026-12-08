"""Publish and retrieve disposable classical and ML-DSA-44 events."""
import asyncio
import json
import os
from stroma import Event, Keys, RelayClient
from nqsafe import PQEvent, get_backend
from pqclient import query_events

def relay_pool_from_env():
    value = os.environ.get("RELAY_POOL", "ws://localhost:8735")
    relays = [url.strip() for url in value.split(",") if url.strip()]
    if not relays:
        raise ValueError("RELAY_POOL must contain at least one relay URL")
    return relays


RELAY_POOL = relay_pool_from_env()


def display_event(event, algorithm, stage):
    # Only public wire fields; never serialize a keypair or backend object.
    data = event.data()
    public = {field: data.get(field) for field in
              ("id", "pubkey", "created_at", "kind", "tags", "content", "sig")}
    print(f"\n--- {algorithm}: {stage} ---")
    print(json.dumps(public, indent=2, ensure_ascii=False))
    print(f"Public key: {len(bytes.fromhex(public['pubkey']))} bytes")
    if public['sig']:
        print(f"Signature: {len(bytes.fromhex(public['sig']))} bytes")
    if algorithm.startswith(('ML-DSA-', 'SLH-DSA-')):
        print("Signing input: 32-byte event ID (SHA-256 of canonical event); context: empty")


async def verify_retrieval(url, published, algorithm):
    # Separate exact-ID queries avoid ambiguous combined-filter behavior.
    events = await query_events(url, {"ids": [published.id]})
    matches = [event for event in events if event.id == published.id]
    if not matches:
        raise RuntimeError(f"{algorithm} event {published.id} was not retrieved from {url}")
    for event in matches:
        if event.data() != published.data():
            raise RuntimeError(f"{algorithm} retrieved event differs from the published event")
        if not PQEvent.load(event.data()).is_valid():
            raise RuntimeError(f"{algorithm} retrieved event failed verification")
    print(f"Retrieved {algorithm}: {published.id}; valid: True; relay: {url}")


async def main():
    algorithm = os.environ.get('PQRELAY_DEMO_ALGORITHM', 'ML-DSA-44')
    keys = get_backend(algorithm).generate_signing_keypair()
    pq_event = PQEvent(pub_key=keys.public_key.hex(), content="quantum event",
                       tags=[["t", "quantum_safe"]] + ([] if algorithm == 'ML-DSA-44' else [['alg', algorithm]]), kind=1711)
    pq_event._get_id()
    display_event(pq_event, algorithm, "before signing")
    pq_event.sign(keys.secret_key.hex())
    regular_keys = Keys()
    regular = Event(kind=1711, content="regular event", pub_key=regular_keys.public_key_hex())
    display_event(regular, "secp256k1 / BIP-340", "before signing")
    regular.sign(regular_keys)
    for url in RELAY_POOL:
        client = RelayClient(url)
        for event, label in ((regular, "secp256k1 / BIP-340"), (pq_event, algorithm)):
            display_event(event, label, f"signed event publishing to {url}")
            result = await client.publish(event)
            if not result.accepted:
                raise RuntimeError(f"Relay rejected event: {result.message}")
            print(f"Accepted: {event.id}")
        await verify_retrieval(url, regular, "secp256k1 / BIP-340")
        await verify_retrieval(url, pq_event, algorithm)
        print(f"PASS: classical and {algorithm} publish/retrieve/verify round trips on {url}")


if __name__ == "__main__":
    asyncio.run(main())


