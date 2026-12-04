"""USB-keyboard Ctrl+Alt+Del reset fix (UsbRtDxe): hard reset 0x06 -> full reset 0x0E.

UsbRtDxe (FFS 171F43DC-C4D9-47A6-9641-65DDCDD5AA30) handles USB keyboard reports before the OS loads. Its key
handler sets 'mov ebx,6' (6 = key slots in a boot-protocol report, used as the loop count) and, on
Ctrl+Alt+Del, reuses bl as the reset value:

    mov edx, 0CF9h ; mov al, bl ; out dx, al ; jmp $        (ba f9 0c 00 00 | 8a c3 | ee | eb fe)

0x06 powers this board family off. 'mov al,bl' (8A C3) -> 'mov al,0Eh' (B0 0E), same length; ebx stays the
loop count. The DXE volume is then recompressed with the LZMA SDK encoder, as in the earlier steps.

Input: the output of build_sec_reset.py.
python -I build_usb_cad.py <b760i|snowdream> in.bin out.bin workdir   (LZMA_EXE = LZMA SDK encoder)
"""
import sys, os, struct, lzma, hashlib, uuid, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quietboot

board, src, out, wd = sys.argv[1:5]
os.makedirs(wd, exist_ok=True)
CFG = {'b760i': (0x4D10C0, '3795c8147f8765f5ae89351a786824ed875989fd691edf25e4d5b5840f2043cd'),
       'snowdream': (0x4910C0, '3925aab76a2573c409ff7dd9d2ed3e5e7b917e6fb39367eee3172e8822d40466')}
FILE, want = CFG[board]
img = bytearray(open(src, 'rb').read())
assert hashlib.sha256(img).hexdigest() == want, 'input is not the build_sec_reset.py output'
GUID_LZMA = uuid.UUID('EE4E5898-3914-4259-9D6E-DC7BD79403CF').bytes_le
FV = 0x470000
fv_end = FV + struct.unpack_from('<Q', img, FV + 0x20)[0]
sec = FILE + 24; ss = int.from_bytes(img[sec:sec + 3], 'little'); doff = struct.unpack_from('<H', img, sec + 20)[0]
assert img[sec + 3] == 0x02 and img[sec + 4:sec + 20] == GUID_LZMA
raw = bytearray(lzma.decompress(bytes(img[sec + doff:sec + ss]), format=lzma.FORMAT_ALONE))

# locate UsbRtDxe and the site inside it
G = uuid.UUID('171F43DC-C4D9-47A6-9641-65DDCDD5AA30').bytes_le
assert raw.count(G) == 1
fo = raw.index(G); fsz = int.from_bytes(raw[fo + 0x14:fo + 0x17], 'little')
assert fo % 8 == 0 and raw[fo + 0x12] == 0x07 and raw[fo + 0x13] & 0x40 == 0, 'UsbRtDxe FFS / checksum attr'
PAT = bytes.fromhex('baf90c0000' '8ac3' 'ee' 'ebfe')
mod = raw[fo:fo + fsz]
assert mod.count(PAT) == 1 and raw.count(PAT) == 1, 'Ctrl+Alt+Del reset not found exactly once'
site = raw.index(PAT) + 5
# bl must come from 'mov ebx,6' at the top of the same function
fn = raw.rfind(b'\xcc\xcc', site - 0x400, site) + 2
assert raw[fn:site].count(b'\xbb\x06\x00\x00\x00') == 1, 'mov ebx,6 not found in the handler'
raw[site:site + 2] = b'\xb0\x0e'
mz = raw.rfind(b'MZ', fo, site)
print(f'  UsbRtDxe Ctrl+Alt+Del reset at DXE+{site:#x} (module+{site - mz:#x}): mov al,bl -> mov al,0Eh')

# recompress (LZMA SDK, no end marker, 16 MiB dictionary) and rebuild the FFS file in place
c = quietboot._sdk(bytes(raw), wd, 'dxe_usbcad')
section = bytearray(img[sec:sec + doff]); section[0:3] = (doff + len(c)).to_bytes(3, 'little'); section += c
newfile = quietboot._hdr(img[FILE:FILE + 24], 24 + len(section)) + bytes(section)
old_end = FILE + 24 + ss
assert all(b == 0xFF for b in img[(old_end + 7) & ~7:fv_end]) and FILE + len(newfile) <= fv_end
img[FILE:fv_end] = newfile + b'\xff' * (fv_end - FILE - len(newfile))
print(f'  DXE file {ss + 24} -> {len(newfile)}, free after {fv_end - FILE - len(newfile)}')

# verify: decode the stream we just wrote, with Python and with the SDK's own decoder
s2 = int.from_bytes(img[sec:sec + 3], 'little')
assert lzma.decompress(bytes(img[sec + doff:sec + s2]), format=lzma.FORMAT_ALONE) == bytes(raw)
cp = os.path.join(wd, 'dxe_usbcad.lzma'); dp = os.path.join(wd, 'dxe_usbcad.check')
subprocess.run([quietboot.LZ, 'd', cp, dp], check=True, capture_output=True)
assert open(dp, 'rb').read() == bytes(raw), 'SDK decoder output differs'
print('  recompressed DXE decodes byte-identical (Python liblzma + LZMA SDK decoder)')

open(out, 'wb').write(img)
open(os.path.join(wd, 'dxe_usbcad_expected.raw'), 'wb').write(raw)
print('sha256', hashlib.sha256(img).hexdigest())
