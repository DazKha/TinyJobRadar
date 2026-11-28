"""Non-billable network checks; never reads or prints API credentials."""

import socket
import sys

import httpx

HOST = "agent.tinyfish.ai"


def main():
    try:
        socket.getaddrinfo(HOST, 443)
    except socket.gaierror as e:
        print(f"DNS failure for {HOST}: {e}. Check network/DNS or run on another host.")
        return 1
    print("DNS: OK")
    try:
        r = httpx.get(f"https://{HOST}/", timeout=10, follow_redirects=False)
        print(f"HTTPS: reachable (HTTP {r.status_code}); API credentials not tested.")
    except httpx.RequestError as e:
        print(f"HTTPS failure: {type(e).__name__}: {e}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
