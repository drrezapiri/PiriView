"""Portable NIfTI stems, allocated in project order within one export directory."""
import re
import unicodedata


# Leave room for the label sidecar suffix and the writers' staging filenames.
_STEM_BYTES = 120
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f\ud800-\udfff]+')
_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])', re.I)


def _shorten(text, budget):
    return text.encode('utf-8')[:budget].decode('utf-8', errors='ignore').rstrip(' .')


def _stem(name, fallback):
    text = unicodedata.normalize('NFC', name or '').strip().rstrip(' .')
    text = re.sub(r'\.nii(?:\.gz)?$', '', text, flags=re.I)
    text = _INVALID.sub('_', text).strip(' .')
    if not text.strip('._ '):
        return fallback
    text = _shorten(text, _STEM_BYTES)
    if _DEVICE.fullmatch(text.partition('.')[0].rstrip(' ')):
        text = '_' + text
    return text


class ExportNames:
    def __init__(self):
        self.used = set()
        self.next_index = {}

    def reserve(self, name, fallback):
        base = _stem(name, fallback)
        base_key = base.upper().casefold()
        index = self.next_index.get(base_key, 1)
        while True:
            suffix = '' if index == 1 else f'_{index}'
            stem = _shorten(base, _STEM_BYTES - len(suffix)) + suffix
            key = stem.upper().casefold()
            if key not in self.used:
                self.used.add(key)
                self.next_index[base_key] = index + 1
                return stem
            index += 1

    def binary(self, mask_stem, label_name, value):
        # Keep both names visible even for long segmentation titles.
        label = _stem(label_name, f'label_{value}')
        return self.reserve(f'{_shorten(mask_stem, _STEM_BYTES // 2)} - {label}', f'label_{value}')
