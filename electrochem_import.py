"""Conservative routing hints for electrochemical data imports.

Classification never validates a measurement or authorizes an analysis; the
selected workflow must still validate the file and protocol itself.
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
import re


class ImportMethod(Enum):
    FULL_CYCLING = 'full_cycling'
    FULL_RATE = 'full_rate'
    SYMMETRIC = 'symmetric'
    SYMMETRIC_RATE = 'symmetric_rate'
    TAFEL = 'tafel'
    AURBACH_CE = 'aurbach_ce'
    LONG_CYCLE_CE = 'long_cycle_ce'
    CONFIRM_TAFEL = 'confirm_tafel'
    CONFIRM_AURBACH_CE = 'confirm_aurbach_ce'
    UNSUPPORTED = 'unsupported'


_TAFEL = re.compile(r'taf{1,2}el|塔菲[尔爾]', re.IGNORECASE)
_AURBACH = re.compile(r'aurbach|(?<![a-z])ace(?![a-z])', re.IGNORECASE)
_LONG_CE = re.compile(r'(?<![a-z])ce(?![a-z])|ma\s*ce(?![a-z])|库[仑伦]效率|循环效率', re.IGNORECASE)
_OTHER_MEASUREMENT = re.compile(
    r'(?<![a-z])(?:cv|eis|lsv|gcd)(?![a-z])|充放电', re.IGNORECASE
)
_POTENTIAL = re.compile(r'potential\s*/\s*v', re.IGNORECASE)
_CURRENT = re.compile(r'current\s*/\s*a', re.IGNORECASE)
_HEADER_BYTE_LIMIT = 16 * 1024
_HEADER_LINE_LIMIT = 100


def _has_chi_header(path: Path) -> bool:
    """Inspect a small text prefix only; an unreadable prefix stays ambiguous."""
    try:
        with path.open('rb') as stream:
            raw = stream.read(_HEADER_BYTE_LIMIT)
    except OSError:
        return False
    if b'\x00' in raw:
        return False
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        # A bounded prefix can terminate in a multibyte character. Discarding
        # an incomplete suffix cannot invent the ASCII column labels.
        text = raw.decode('gb18030', errors='ignore')
    preamble = []
    for line in text.splitlines()[:_HEADER_LINE_LIMIT]:
        fields = [part.strip() for part in re.split(r'[,\t]' if ',' in line or '\t' in line else r'\s+', line.strip())]
        if any(_POTENTIAL.fullmatch(field) for field in fields) and any(_CURRENT.fullmatch(field) for field in fields):
            return not _OTHER_MEASUREMENT.search('\n'.join((*preamble, line)))
        preamble.append(line)
    return False


def classify_import(path: str | Path) -> ImportMethod:
    """Suggest a workflow from filename and a bounded CHI header, never binary contents."""
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix not in {'.txt', '.csv', '.ndax', '.cex', '.xlsx'}:
        return ImportMethod.UNSUPPORTED
    name = source.stem
    tafel = bool(_TAFEL.search(name))
    aurbach = bool(_AURBACH.search(name))
    long_cycle = bool(_LONG_CE.search(name))
    other = bool(_OTHER_MEASUREMENT.search(name))
    symmetric = r'对称|對稱|dui.?chen|(?<![a-z])symmetric'
    rate = r'倍率|(?<![a-z])rate(?![a-z])'
    if suffix in {'.ndax', '.cex'}:
        full = r"全电池|全電池|full[ _-]?cell|(?<![A-Za-z])LFP(?![A-Za-z])"
        full_path = next((part for part in source.parent.parts if re.search(r"全电池|全電池|full[ _-]?cell",part,re.I)), None)
        cycling_path = any(re.search(r"循环与充放电曲线|cycling",part,re.I) for part in source.parent.parts)
        rate_path = any(re.search(rate,part,re.I) for part in source.parent.parts)
        if not re.search(r'(?<![a-z])(?:cv|eis)(?![a-z])|阻抗|伏安', name, re.I):
            if (re.search(full,name,re.I) or full_path) and (re.search(rate,name,re.I) or (full_path and rate_path)):
                return ImportMethod.FULL_RATE
            if re.search(full,name,re.I) or (full_path and cycling_path):
                return ImportMethod.FULL_CYCLING
        if re.search(symmetric, name, re.I):
            return ImportMethod.SYMMETRIC_RATE if re.search(rate, name, re.I) else ImportMethod.SYMMETRIC
        if any(re.search(symmetric, part, re.I) for part in source.parent.parts) and (
            re.search(rate, name, re.I) or any(re.search(rate, part, re.I) for part in source.parent.parts)
        ):
            return ImportMethod.SYMMETRIC_RATE
    if suffix == '.ndax':
        if aurbach and not tafel and not other:
            return ImportMethod.AURBACH_CE
        if long_cycle and not (tafel or aurbach):
            return ImportMethod.LONG_CYCLE_CE
        return ImportMethod.CONFIRM_AURBACH_CE
    if suffix == '.cex' or (suffix in {'.csv', '.xlsx'} and long_cycle and not (tafel or aurbach)):
        return ImportMethod.LONG_CYCLE_CE
    if suffix == '.xlsx':
        return ImportMethod.UNSUPPORTED
    if aurbach or other:
        return ImportMethod.CONFIRM_TAFEL
    if tafel:
        return ImportMethod.TAFEL
    return ImportMethod.TAFEL if _has_chi_header(source) else ImportMethod.CONFIRM_TAFEL
