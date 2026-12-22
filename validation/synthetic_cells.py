"""Deterministic synthetic Neware fixtures, with no experimental input."""
from pathlib import Path
import struct
from zipfile import ZipFile, ZipInfo


def _write(path, protocol, records):
    def page(kind):
        block = bytearray(8192)
        block[:4] = bytes((kind, 0, 11, 0))
        return block
    data, run, steps = page(1), page(18), page(7)
    # Program current and recorded current must agree for rate segmentation.
    currents = {r[0]: r[7] if len(r) > 7 else 1 for r in records}
    lines = []
    for index, kind, duration, cutoff, start, loops in protocol:
        main = f'<Curr Value="{currents.get(index, 1):g}"/><Time Value="{duration * 1000}"/>'
        if cutoff is not None:
            main += f'<Stop_Volt Value="{cutoff * 10000}"/>'
        other = '' if start is None else f'<Start_Step Value="{start}"/><Cycle_Count Value="{loops}"/>'
        lines.append(f'<Step Step_ID="{index}" Step_Type="{kind}"><Limit><Main>{main}</Main><Other>{other}</Other></Limit></Step>')
    xml = '<root><config><Step_Info>' + ''.join(lines) + '</Step_Info></config></root>'
    row_index = 0
    for j, record in enumerate(records):
        program, kind, cycle, duration, end_q, v0, v1 = record[:7]
        current_scale = currents[program]
        struct.pack_into('<ii16xb', steps, 4228 + 37*j, cycle, program, kind)
        for k in range(13):
            fraction = k / 12
            voltage = v0 + (v1 - v0)*fraction
            if kind == 2 and v0 < 1:
                voltage = [-0.03, -0.06, -0.12, -0.085, -0.08, -0.08, -0.08,
                           -0.08, -0.08, -0.08, -0.08, -0.08, -0.08][k]
            current = -current_scale if kind == 2 else current_scale if kind == 1 else 0.0
            struct.pack_into('<ff', data, 4228 + 8*row_index, voltage*10000, current)
            q = end_q*fraction*3600
            charge, discharge = (q, 0.) if kind == 1 else (0., q)
            struct.pack_into('<ixffff8xiiiih', run, 4228 + 47*row_index,
                             int(duration*fraction*1000), charge, discharge, charge*2,
                             discharge*2, 100, 1700000000 + row_index, j+1, row_index+1, 123)
            row_index += 1
    with ZipFile(path, 'w') as archive:
        for name, content in [('data.ndc', data), ('data_step.ndc', steps),
                              ('data_runInfo.ndc', run), ('Step.xml', xml.encode('utf8'))]:
            archive.writestr(ZipInfo(name, (2020, 1, 1, 0, 0, 0)), content)


def generate(directory: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=False)
    protocol = [(2,2,3600,None,None,None),(3,1,3600,1.0,None,None),(4,5,0,None,2,3)]
    records = []
    for cycle in range(1,4):
        records += [(2,2,cycle,3600,1.,0.2,-0.1),(3,1,cycle,3600,0.9,0.1,1.0)]
    path = directory / 'synthetic-cycle.ndax'
    _write(path, protocol, records)
    ace_protocol = [(1,2,3600,None,None,None),(2,1,1800,None,None,None),
                    (3,2,1800,None,None,None),(4,5,0,None,2,2),(5,1,3600,1.,None,None)]
    ace_records = [(1,2,1,3600,1.,0.2,-0.1)]
    for cycle in range(2,4):
        ace_records += [(2,1,cycle,1800,.5,0.1,0.3),(3,2,cycle,1800,.5,0.2,-0.1)]
    ace_records += [(5,1,4,3600,.9,0.1,1.)]
    full_protocol = [(2,1,3600,None,None,None),(3,2,3600,None,None,None),(4,5,0,None,2,3)]
    full_records = []
    for cycle in range(1, 4):
        full_records += [(2,1,cycle,3600,1.,3.1,4.1),(3,2,cycle,3600,0.9,4.0,3.0)]
    full = directory / 'synthetic-full.ndax'
    _write(full, full_protocol, full_records)
    rate = directory / 'synthetic-rate.ndax'
    rate_protocol = [(2,1,3600,None,None,None),(3,2,3600,None,None,None),
                     (5,1,3600,None,None,None),(6,2,3600,None,None,None)]
    rate_records = [(*record, 1.0) if i < 2 else
                    (5 if record[1] == 1 else 6, *record[1:], 2.0)
                    for i, record in enumerate(full_records)]
    _write(rate, rate_protocol, rate_records)
    ace = directory / 'synthetic-ace.ndax'
    _write(ace, ace_protocol, ace_records)
    return {'half':path,'ace':ace,'profiles':path,'full_cycling':full,'full_rate':rate,'symmetric':path}
