# Task 2b report: badges, money, flags

Status: DONE (money and flags both pinned).

## sb1.flags = SaveBlock1+0x13C0 (size 300)
- Signature (roms/seaglass-3.0-b9f4d332/flag_signature.json): set 1000 (Route 102 Potion), 0x500+{318,615,333,603,535}; clear 0x500+{265,266}, 2151..2158 (badges).
- Scanned 0x3000 bytes of SaveBlock1 at every byte offset: exactly one match, 0x13C0 (vanilla Emerald 0x1270). TRAINER_FLAGS_START = 0x500 confirmed by that match.
- Live read_state after discovery: badges [], flag(1000) True, flag(1598) True, flag(1545) False, flag(2151) False.

## sb1.money = SaveBlock1+0x490 (size 4)
- u32 XOR full u32 sb2.encryptionKey (SB2+0xAC). Key at the time 0x56FB5BBB (0x9827B342 in an earlier probe; the key and SaveBlock addresses change between menu visits, so the reader reads both in the same round trip).
- Confirmed against the screen: START > Berlioz (trainer card) showed MONEY 3556, 0 badges; decrypted value 3556. Only one aligned u32 in 0x3000 bytes decrypts to 3556. Left the game in the overworld (B x4), nothing bought or sold.

## Decisions
D-104 in docs/decision-log.md. Badge flag numbers live in profile.mechanics.badge_flags (no hard-coded numbers in Python). snapshot_from keeps "badges" as a count (existing tests, level cap) and adds "badge_numbers". The step is `flags` in EXTRA_STEPS, needs flag_signature.json and asks the trainer-card money.
