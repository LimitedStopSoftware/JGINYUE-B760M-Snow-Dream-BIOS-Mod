"""SEC reset fix: the last 0x06 ('hard reset') CF9 write on the reset path becomes 0x0E (full reset).

SecCore (FFS 1BA0062E-C779-4582-8566-336AE8F78F09, the first code run after any reset, 16-bit real mode,
execute-in-place in the top flash block) does:

    mov eax, 80000060h ; mov dx, 0CF8h ; out dx, eax   ; PCI 0:0.0 reg 60h = PCIEXBAR
    mov dx, 0CFCh      ; in eax, dx    ; cmp eax, 0 ; je go_on
    mov dx, 0CF9h      ; mov al, 06h   ; out dx, al    ; <- hard reset

A full or hard reset clears PCIEXBAR, so it is only non-zero after a CPU-only reset (INIT, the 8042 'pulse
reset' 0xFE to port 64h, triple fault): then SEC forces a hard reset, and a 0x06 hard reset powers this
board family OFF. This makes it 0x0E like every other reset site (CHANGELOG section 1).

Same location on the B760I GAMING (JYB7IG13) and the B760M Snow Dream D4 (JYRPL014).
python -I build_sec_reset.py <b760i|snowdream> in.bin out.bin
"""
import sys, hashlib, uuid

INPUTS = {  # sha256 of the input image (the previous release) -> label
    'b760i': ('6044b57613a2066ed8dbf8a3d44a4b1c2a87fe46cc9bc310f9b06f9c612d1638', 'JYB7IG13_mod9'),
    'snowdream': ('920974c22dd03eca90fef70676626128dcb1e93e62c05385c8982b3113377906', 'JYRPL014_mod8'),
}
board, src, out = sys.argv[1:4]
img = bytearray(open(src, 'rb').read())
assert len(img) == 16 << 20
assert hashlib.sha256(img).hexdigest() == INPUTS[board][0], f'input is not {INPUTS[board][1]}'

PAT = bytes.fromhex('66b860000080' 'baf80c' '66ef' 'bafc0c' '66ed' '6683f800' '7406' 'baf90c' 'b006' 'ee')
assert img.count(PAT) == 1, 'SEC PCIEXBAR check not found exactly once'
p = img.index(PAT)
site = p + len(PAT) - 2          # the 06 of 'mov al,06h'
assert site == 0xFFA538 and img[site] == 0x06, hex(site)

# containing FFS file: must be the SEC core, with no data checksum to keep in step
SEC = uuid.UUID('1BA0062E-C779-4582-8566-336AE8F78F09').bytes_le
for o in range(site & ~7, site - 0x100000, -8):
    sz = int.from_bytes(img[o + 0x14:o + 0x17], 'little')
    if img[o:o + 16] == SEC and o + sz > site:
        break
else:
    raise SystemExit('SEC core FFS header not found')
assert img[o + 0x12] == 0x03, 'not a SECURITY_CORE file'
attr = img[o + 0x13]
assert attr & 0x40 == 0, 'FFS_ATTRIB_CHECKSUM set: data checksum would need updating'
assert img[o + 0x11] == 0xAA, 'file data checksum is not the fixed 0xAA'

img[site] = 0x0E
open(out, 'wb').write(img)
print(f'  SecCore (FFS @ {o:#x}) PCIEXBAR-check reset at {site:#x}: 0x06 -> 0x0E')
print('sha256', hashlib.sha256(img).hexdigest())
