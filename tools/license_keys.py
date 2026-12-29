"""Generate an Ed25519 keypair for Macroribai access-code signing.

Run:
    python tools/license_keys.py

Put the printed PUBLIC_KEY_B64 inside `macroribai/licensing.py`.
Upload ED25519_PRIVATE_KEY ONLY to Cloudflare (`npx wrangler secret put ED25519_PRIVATE_KEY`).
Never commit the private key to Git.
"""
import base64

from nacl.signing import SigningKey

# DER PKCS#8 wrapper for a 32-byte raw Ed25519 seed (RFC 8410).
_PKCS8_ED25519_PREFIX = bytes.fromhex("302e020100300506032b657004220420")


def generate_keypair_b64():
    sk = SigningKey.generate()
    pkcs8_der = _PKCS8_ED25519_PREFIX + bytes(sk)
    raw_pub = bytes(sk.verify_key)
    return base64.b64encode(pkcs8_der).decode("ascii"), base64.b64encode(raw_pub).decode("ascii")


def main():
    priv_b64, pub_b64 = generate_keypair_b64()
    print("=== Macroribai Ed25519 Keypair ===")
    print()
    print("1) CLIENT PUBLIC KEY -> put into macroribai/licensing.py (PUBLIC_KEY_B64):")
    print(f'PUBLIC_KEY_B64 = "{pub_b64}"')
    print()
    print("2) SERVER PRIVATE KEY -> keep SECRET, upload ONLY to Cloudflare Worker secret:")
    print("   npx wrangler secret put ED25519_PRIVATE_KEY")
    print(priv_b64)


if __name__ == "__main__":
    main()
