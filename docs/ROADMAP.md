# vinezip roadmap

vinezip proves an encrypted backup can actually be restored. Encryption is [age](https://github.com/FiloSottile/age)
in post-quantum mode (ML-KEM-768 + X25519 key exchange, ChaCha20-Poly1305 for the data) — no settings, so there's
no way to pick something weaker.

## v1 — personal use (current)

Done:
- Restore drill for `.zip.age` and `.tar.gz.age`: decrypt, server-fingerprint check, safe name planning
  (Unicode, long paths, case collisions, unsafe paths), extract, re-verify every file from disk, clean up.
- Plain-English errors with next steps; offer to delete key + verified plaintext after a pass.
- CI on Windows, macOS, Linux.

Next, in order:
1. **Built-in encryption, key flow A** — give the key once at the start; the public key is derived from it with
   `age-keygen -y`; encrypt, then verify, in one run. Never overwrites; a half-written `.age` is always removed.
2. **Encrypt a folder** — pack a folder and encrypt it in one stream (no plaintext archive on disk), then verify the
   restore matches the original files byte for byte.
3. **Local backup log** — on this computer only: date, backup name, fingerprints, verdict. Shows "last verified"
   and detects a cloud copy that doesn't match what you uploaded.
4. **Quick verify** — check every file's checksum without extracting files to disk.
5. **Desktop app** (PySide6) packaged as an `.exe` / `.app` in CI. Design: `docs/mockups/vinezip-prototype.html`.
6. Logo: simplified small variant for 16–24 px (taskbar / tab icon).

Parked for v1: monthly reminder (local notification / calendar file).

## Before anyone else uses it — must-haves

These are required before vinezip is shared with anyone. Run a proper scoping pass (`/ideate`) first.

1. **Guided key setup.** vinezip creates the key and walks the person through saving it (password manager,
   printable recovery sheet, or USB), then proves it works by test-unlocking a sample before the first real backup.
   A lost key means the backup is gone forever — nobody can recover it.
2. **Two keys per backup.** Every backup is encrypted to a main key *and* an offline backup key (age supports
   several recipients), so losing one key isn't fatal.
3. **Password-protected key file.** The key file itself is encrypted with a passphrase, so a leaked key file is
   useless on its own. (Check: key flow A derives the public key with `age-keygen -y`, which needs the unlocked
   key — design for this.)
4. **"What vinezip protects against" page** in plain language. Protects against: cloud breaches, stolen laptops,
   snooping. Does not protect against: malware on your computer, a lost key, a weak passphrase.
5. **Signed, verifiable releases.** Published checksums and signatures, CI actions pinned to exact versions, the
   bundled `age` binary verified at build time, and a code-signing certificate (removes "unknown publisher"
   warnings; ~$100–300/yr Windows, $99/yr Apple).
6. **Spanish translation** and an accessibility pass. *(was #10)*
7. **Updates:** manual "check for updates" with signature-verified downloads — never silent auto-update; no network
   use by default. *(was #11)*

Also before going public: name / trademark / domain check, and the public items of the definition of done
(landing page, privacy policy + terms, support email, one real non-me user completing the core flow).
