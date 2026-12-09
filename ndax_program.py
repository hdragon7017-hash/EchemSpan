"""Read the XML program stored in a Neware NDAX archive."""

import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def read_ndax_step_xml(source: Path) -> ET.Element:
    with ZipFile(source) as archive:
        raw = archive.read("Step.xml")
    declaration = re.search(br'encoding\s*=\s*["\x27]([^"\x27]+)', raw[:256], re.I)
    declared = declaration.group(1).decode("ascii") if declaration else "utf-8"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif declared.lower().replace("-", "") in ("gb2312", "gbk", "gb18030"):
        encoding = "gb18030"
    else:
        encoding = declared
    try:
        xml = raw.decode(encoding)
    except UnicodeDecodeError:
        if encoding.lower() != "utf-8":
            raise
        xml = raw.decode("gb18030")
    return ET.fromstring(xml)
