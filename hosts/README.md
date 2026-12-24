# Demo hosts

Two fictional client applications that show guidance from Swift: `bank` (<http://localhost:8091>) and `portal`
(<http://localhost:8092>). They start with the rest of the stack. `seed-demo` gives them their keys and packages.

| File | Use it for |
|---|---|
| `shared/swift_client.py` | Model B. Signs the user claim and calls Swift. Standard library only. |
| `shared/swift_package.py` | Model A. The reference verifier for signed packages. Needs `cryptography`. |
| `shared/server.py`, `shared/page/` | The demonstration page and its server. Not a template for a real application. |

## Rules for a real host

- Keep the API key and the claim secret on your server. A browser or a mobile app must never hold them.
- Make a new claim for each request. It works once, and for five minutes at most.
- Send your own stable user id as `sub`, not a name or an e-mail address.
- Get Swift's public keys (`GET /api/package-keys`) when you set the host up, and pin them. Never take a key from
  a package.
- Open a package with `open_package` each time you use it, so that the expiry is checked. Keep the clock right.
- Report the package you run (`POST /api/host/deployments`) and stop using it when `usable` is false.
- Show what `reason` says. Do not fall back to an older copy or another language.
