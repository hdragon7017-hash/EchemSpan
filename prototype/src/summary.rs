use serde_json::{json, Value};
use std::{collections::HashMap, fs::File, io::Read, path::Path};

const LIMIT: u64 = 64 * 1024 * 1024;
const MAX_ROWS: usize = 1_000_000;
const MAX_COLS: usize = 4096;
type Rows = Vec<Vec<String>>;
type Sections = Vec<(String, Rows)>;
fn read_limited<R: Read>(r: R, size: u64) -> Result<Vec<u8>, String> {
    if size > LIMIT {
        return Err("Table exceeds size limit / 表格超过读取上限".into());
    }
    let mut b = Vec::new();
    r.take(LIMIT + 1)
        .read_to_end(&mut b)
        .map_err(|e| e.to_string())?;
    if b.len() as u64 > LIMIT {
        return Err("Table exceeds size limit / 表格超过读取上限".into());
    }
    Ok(b)
}
fn optional_entry(z: &mut zip::ZipArchive<File>, name: &str) -> Result<Option<Vec<u8>>, String> {
    let f = match z.by_name(name) {
        Ok(f) => f,
        Err(zip::result::ZipError::FileNotFound) => return Ok(None),
        Err(e) => return Err(format!("Cannot read {name}: {e}")),
    };
    let size = f.size();
    let b = read_limited(f, size)?;
    if b.len() as u64 != size {
        return Err(format!("Invalid ZIP entry size: {name}"));
    }
    Ok(Some(b))
}
fn entry(z: &mut zip::ZipArchive<File>, name: &str) -> Result<Vec<u8>, String> {
    optional_entry(z, name)?.ok_or_else(|| format!("Missing ZIP entry: {name}"))
}
// Match Python's removal of quoted and backslash-escaped format text.
fn format_has_percent(format: &str) -> bool {
    let mut quoted = false;
    let mut escaped = false;
    for c in format.chars() {
        if escaped {
            escaped = false;
            continue;
        }
        if c == '\\' {
            escaped = true;
            continue;
        }
        if c == '"' {
            quoted = !quoted;
            continue;
        }
        if c == '%' && !quoted {
            return true;
        }
    }
    false
}
// The same date/time test as openpyxl: first section, ignore quoted and
// bracketed literals except elapsed [h], [m], [s], and escaped symbols.
fn format_is_date(format: &str) -> bool {
    let first = format.split(';').next().unwrap_or("");
    let mut iter = first.chars().peekable();
    let mut previous = None;
    while let Some(c) = iter.next() {
        if c == '"' {
            for ch in iter.by_ref() {
                if ch == '"' {
                    break;
                }
            }
            previous = None;
            continue;
        }
        if c == '[' {
            let mut bracket = String::new();
            for ch in iter.by_ref() {
                if ch == ']' {
                    break;
                }
                bracket.push(ch);
            }
            if ["h", "hh", "m", "mm", "s", "ss"].contains(&bracket.as_str()) {
                return true;
            }
            previous = None;
            continue;
        }
        if "dmhysDMHYS".contains(c) && previous != Some('_') && previous != Some('\\') {
            return true;
        }
        previous = Some(c);
    }
    false
}
fn xml(b: &[u8]) -> Result<&str, String> {
    std::str::from_utf8(b).map_err(|e| e.to_string())
}
fn decode_csv(b: &[u8]) -> Result<String, String> {
    if b.starts_with(&[0xff, 0xfe]) || b.starts_with(&[0xfe, 0xff]) {
        let enc = if b[0] == 0xff {
            encoding_rs::UTF_16LE
        } else {
            encoding_rs::UTF_16BE
        };
        let (s, _, bad) = enc.decode(&b[2..]);
        if bad {
            return Err("Invalid UTF-16 CSV".into());
        }
        return Ok(s.into_owned());
    }
    let b = b.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(b);
    if let Ok(s) = std::str::from_utf8(b) {
        return Ok(s.to_owned());
    }
    let (s, _, bad) = encoding_rs::GB18030.decode(b);
    if bad {
        Err("Invalid CSV encoding".into())
    } else {
        Ok(s.into_owned())
    }
}
fn csv_rows(s: &str) -> Result<Rows, String> {
    let mut rows = Vec::new();
    let mut row = Vec::new();
    let mut field = String::new();
    let mut quoted = false;
    let mut after_quote = false;
    let mut it = s.chars().peekable();
    let mut remaining_cells = 8_000_000usize;
    while let Some(c) = it.next() {
        if quoted {
            if c == '"' {
                if it.peek() == Some(&'"') {
                    field.push('"');
                    it.next();
                } else {
                    quoted = false;
                    after_quote = true;
                }
            } else {
                field.push(c);
            }
            continue;
        }
        if matches!(c, ',' | '\r' | '\n') {
            remaining_cells = remaining_cells.checked_sub(1).ok_or("Too many CSV cells")?;
        }
        match c {
            '"' if field.is_empty() && !after_quote => quoted = true,
            ',' => {
                row.push(std::mem::take(&mut field));
                after_quote = false;
            }
            '\r' | '\n' => {
                if c == '\r' && it.peek() == Some(&'\n') {
                    it.next();
                }
                row.push(std::mem::take(&mut field));
                rows.push(std::mem::take(&mut row));
                after_quote = false;
            }
            _ if after_quote => return Err("Malformed quoted CSV / CSV 引号格式错误".into()),
            _ => field.push(c),
        }
        if rows.len() > MAX_ROWS || row.len() > MAX_COLS {
            return Err("Table dimensions exceed limit".into());
        }
    }
    if quoted {
        return Err("Unclosed CSV quote / CSV 引号未闭合".into());
    }
    if !field.is_empty() || !row.is_empty() || after_quote {
        row.push(field);
        rows.push(row);
    }
    Ok(rows)
}
fn col_index(reference: &str) -> Option<usize> {
    let mut n = 0usize;
    let mut seen = false;
    for c in reference.chars() {
        if !c.is_ascii_alphabetic() {
            break;
        }
        seen = true;
        n = n
            .checked_mul(26)?
            .checked_add((c.to_ascii_uppercase() as u8 - b'A' + 1) as usize)?;
        if n > MAX_COLS {
            return None;
        }
    }
    if seen {
        n.checked_sub(1)
    } else {
        None
    }
}
fn sections(path: &Path) -> Result<Sections, String> {
    let ext = path
        .extension()
        .and_then(|x| x.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    let f = File::open(path).map_err(|e| e.to_string())?;
    if ext == "csv" {
        let size = f.metadata().map_err(|e| e.to_string())?.len();
        let bytes = read_limited(f, size)?;
        crate::source::observe(path, &bytes);
        return Ok(vec![(
            path.file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned(),
            csv_rows(&decode_csv(&bytes)?)?,
        )]);
    }
    if ext != "xlsx" {
        return Err("Expected CSV or XLSX / 请选择 CSV 或 XLSX".into());
    }
    let mut z = zip::ZipArchive::new(f).map_err(|e| e.to_string())?;
    if z.len() > 10000 {
        return Err("Too many ZIP entries".into());
    }
    let wb = entry(&mut z, "xl/workbook.xml")?;
    let rel = entry(&mut z, "xl/_rels/workbook.xml.rels")?;
    let wd = roxmltree::Document::parse(xml(&wb)?).map_err(|e| e.to_string())?;
    let rd = roxmltree::Document::parse(xml(&rel)?).map_err(|e| e.to_string())?;
    let mut relationships = HashMap::new();
    for n in rd.descendants().filter(|n| n.has_tag_name("Relationship")) {
        if n.attribute("TargetMode") == Some("External") {
            continue;
        }
        if let (Some(id), Some(t)) = (n.attribute("Id"), n.attribute("Target")) {
            let t = t.trim_start_matches('/');
            let t = if t.starts_with("xl/") {
                t.to_owned()
            } else {
                format!("xl/{t}")
            };
            if !t.split('/').any(|x| x == ".." || x == ".") {
                relationships.insert(id.to_owned(), t);
            }
        }
    }
    let shared = if let Some(b) = optional_entry(&mut z, "xl/sharedStrings.xml")? {
        let d = roxmltree::Document::parse(xml(&b)?).map_err(|e| e.to_string())?;
        if !d.root_element().has_tag_name("sst") {
            return Err("Invalid shared strings XML".into());
        }
        d.descendants()
            .filter(|n| n.has_tag_name("si"))
            .map(|n| {
                n.descendants()
                    .filter(|x| x.has_tag_name("t"))
                    .filter_map(|x| x.text())
                    .collect::<String>()
            })
            .collect::<Vec<_>>()
    } else {
        Vec::new()
    };
    let percent_styles = if let Some(b) = optional_entry(&mut z, "xl/styles.xml")? {
        let d = roxmltree::Document::parse(xml(&b)?).map_err(|e| e.to_string())?;
        if !d.root_element().has_tag_name("styleSheet") {
            return Err("Invalid styles XML".into());
        }
        let mut custom = HashMap::new();
        for n in d.descendants().filter(|n| n.has_tag_name("numFmt")) {
            let id: u32 = n
                .attribute("numFmtId")
                .ok_or("Missing number format ID")?
                .parse()
                .map_err(|_| "Invalid number format ID")?;
            let format = n
                .attribute("formatCode")
                .ok_or("Missing number format code")?;
            if custom
                .insert(id, (format_has_percent(format), format_is_date(format)))
                .is_some()
            {
                return Err("Duplicate number format ID".into());
            }
        }
        let xfs = d
            .descendants()
            .find(|n| n.has_tag_name("cellXfs"))
            .ok_or("Missing cell styles")?;
        let mut styles = Vec::new();
        for xf in xfs.children().filter(|x| x.has_tag_name("xf")) {
            let id: u32 = match xf.attribute("numFmtId") {
                Some(s) => s.parse().map_err(|_| "Invalid style number format ID")?,
                None => 0,
            };
            let style = if let Some(value) = custom.get(&id) {
                *value
            } else if id >= 164 {
                return Err(format!("Missing custom number format {id}"));
            } else {
                (
                    id == 9 || id == 10,
                    (14..=22).contains(&id) || (45..=47).contains(&id),
                )
            };
            styles.push(style);
        }
        if styles.is_empty() {
            return Err("No cell styles".into());
        }
        Some(styles)
    } else {
        None
    };
    let mut result = Vec::new();
    let mut total = 0usize;
    // A sparse sheet can expand to many times the XML size. Include strings
    // copied from the shared pool in the decoded-memory budget as well.
    let mut remaining_cells = 8_000_000usize;
    let mut remaining_rows = 2 * MAX_ROWS;
    let mut remaining_text = 128 * 1024 * 1024usize;
    for sheet in wd.descendants().filter(|n| n.has_tag_name("sheet")) {
        let id = sheet
            .attributes()
            .find(|a| a.name() == "id")
            .map(|a| a.value())
            .ok_or("Sheet relationship missing")?;
        let target = relationships.get(id).ok_or("Sheet relationship invalid")?;
        let b = entry(&mut z, target)?;
        total = total.checked_add(b.len()).ok_or("Workbook too large")?;
        if total > LIMIT as usize {
            return Err("Workbook exceeds size limit".into());
        }
        let d = roxmltree::Document::parse(xml(&b)?).map_err(|e| e.to_string())?;
        let mut rows = Vec::new();
        for row in d.descendants().filter(|n| n.has_tag_name("row")) {
            let row_number = match row.attribute("r") {
                Some(s) => s
                    .parse::<usize>()
                    .map_err(|_| "Invalid worksheet row number")?,
                None => rows.len() + 1,
            };
            if row_number == 0 || row_number > MAX_ROWS || row_number <= rows.len() {
                return Err("Invalid worksheet row order or count".into());
            }
            remaining_rows = remaining_rows
                .checked_sub(row_number - rows.len())
                .ok_or("Too many rows across sheets")?;
            rows.resize_with(row_number - 1, Vec::new);
            let mut cells = Vec::new();
            let mut next = 0;
            for c in row.children().filter(|n| n.has_tag_name("c")) {
                let idx = match c.attribute("r") {
                    Some(r) => col_index(r).ok_or("Invalid cell reference")?,
                    None => next,
                };
                if idx >= MAX_COLS || idx < next {
                    return Err("Invalid cell order or column".into());
                }
                remaining_cells = remaining_cells
                    .checked_sub(idx + 1 - next)
                    .ok_or("Too many worksheet cells")?;
                cells.resize(idx + 1, String::new());
                next = idx + 1;
                let explicit_style = c.attribute("s");
                let style = match explicit_style {
                    Some(s) => Some(s.parse::<usize>().map_err(|_| "Invalid cell style index")?),
                    None => None,
                };
                let (is_percent, is_date) = match (&percent_styles, style) {
                    (Some(styles), Some(i)) => {
                        *styles.get(i).ok_or("Cell style index out of range")?
                    }
                    (Some(styles), None) => styles[0],
                    (None, Some(_)) => return Err("Cell references missing styles".into()),
                    (None, None) => (false, false),
                };
                let typ = c.attribute("t").unwrap_or("n");
                let v = c
                    .children()
                    .find(|n| n.has_tag_name("v"))
                    .and_then(|n| n.text())
                    .unwrap_or("");
                let value = match typ {
                    "s" if v.is_empty() && c.children().any(|n| n.has_tag_name("f")) => {
                        String::new()
                    }
                    "s" => {
                        let i: usize = v.parse().map_err(|_| "Invalid shared string index")?;
                        shared
                            .get(i)
                            .ok_or("Shared string index out of range")?
                            .clone()
                    }
                    "inlineStr" => c
                        .descendants()
                        .filter(|n| n.has_tag_name("t"))
                        .filter_map(|n| n.text())
                        .collect(),
                    // Keep nonnumeric cell types nonempty so an invalid cycle
                    // number never causes an otherwise populated row to disappear.
                    "b" => {
                        if v.is_empty() {
                            String::new()
                        } else {
                            "[boolean]".to_owned()
                        }
                    }
                    "e" => {
                        if v.is_empty() {
                            String::new()
                        } else {
                            v.to_owned()
                        }
                    }
                    "n" if is_date && !v.is_empty() => "[date/time]".to_owned(),
                    "n" if is_percent && !v.is_empty() => {
                        if let Ok(n) = v.parse::<f64>() {
                            let scaled = n * 100.;
                            if !scaled.is_finite() {
                                return Err("Percentage exceeds numeric range".into());
                            }
                            // Scientific notation retains 15 significant digits, as Python .15g.
                            format!("{:.14e}%", scaled)
                        } else {
                            v.to_owned()
                        }
                    }
                    _ => v.to_owned(),
                };
                remaining_text = remaining_text
                    .checked_sub(value.len())
                    .ok_or("Worksheet text too large")?;
                cells[idx] = value;
            }
            rows.push(cells);
        }
        result.push((sheet.attribute("name").unwrap_or("").to_owned(), rows));
    }
    Ok(result)
}
#[derive(Default, Clone)]
struct Headers {
    cycle: Option<(usize, f64)>,
    dep: Option<(usize, f64)>,
    strip: Option<(usize, f64)>,
    ce: Option<(usize, f64)>,
}
fn scale(s: &str) -> Option<f64> {
    let s = s.to_lowercase();
    let chars: Vec<char> = s.chars().collect();
    for (i, c) in chars.iter().enumerate() {
        if *c == '/' || *c == '每' {
            let tail: String = chars[i + 1..]
                .iter()
                .collect::<String>()
                .trim_start()
                .to_owned();
            if ["cm", "mm", "g", "kg", "克", "厘米", "平方"]
                .iter()
                .any(|p| tail.starts_with(p))
            {
                return None;
            }
        }
    }
    let mut found = Vec::new();
    for unit in ["mah", "uah", "μah", "µah", "ah"] {
        for (i, _) in s.match_indices(unit) {
            let before = s[..i].chars().next_back();
            let after = s[i + unit.len()..].chars().next();
            if !before.is_some_and(|c| c.is_ascii_alphabetic())
                && !after.is_some_and(|c| c.is_ascii_alphabetic())
            {
                found.push(unit);
            }
        }
    }
    found.sort();
    found.dedup();
    if found.len() != 1 {
        return None;
    }
    Some(match found[0] {
        "ah" => 1000.,
        "mah" => 1.,
        _ => 0.001,
    })
}
fn headers(row: &[String]) -> Result<Headers, String> {
    let mut h = Headers::default();
    for (i, raw) in row.iter().enumerate() {
        let n: String = raw
            .trim()
            .to_lowercase()
            .chars()
            .filter(|c| !c.is_whitespace() && !"_:-（）()[]【】.".contains(*c))
            .collect();
        let (slot, sc) = if [
            "循环序号",
            "循环号",
            "循环编号",
            "循环数",
            "循环",
            "cyclenumber",
            "cycleindex",
            "cycle",
            "cycleno",
            "cyclenumberindex",
        ]
        .contains(&n.as_str())
        {
            (&mut h.cycle, Some(1.))
        } else if [
            "放电容量",
            "dischargecapacity",
            "dischgcapacity",
            "dchgcapacity",
        ]
        .iter()
        .any(|x| n.contains(x))
        {
            (&mut h.dep, scale(raw))
        } else if ["充电容量", "chargecapacity", "chgcapacity"]
            .iter()
            .any(|x| n.contains(x))
        {
            (&mut h.strip, scale(raw))
        } else if [
            "库仑效率",
            "库倫效率",
            "充放电效率",
            "coulombicefficiency",
            "coulombefficiency",
            "efficiency",
        ]
        .iter()
        .any(|x| n.contains(x))
            || ["ce", "ce%", "ce％"].contains(&n.as_str())
        {
            (
                &mut h.ce,
                if raw.contains('%') || raw.contains('％') {
                    Some(1.)
                } else {
                    None
                },
            )
        } else {
            continue;
        };
        if let Some(sc) = sc {
            if slot.is_some() {
                return Err("Duplicate summary columns / 汇总表存在重复列".into());
            }
            *slot = Some((i, sc));
        }
    }
    Ok(h)
}
fn candidate(h: &Headers) -> bool {
    h.cycle.is_some() && (h.ce.is_some() || (h.dep.is_some() && h.strip.is_some()))
}
fn find_table(path: &Path) -> Result<(Rows, Headers, usize), String> {
    let mut matches = Vec::new();
    for (_, rows) in sections(path)? {
        for (i, row) in rows.iter().take(100).enumerate() {
            let h = headers(row)?;
            if candidate(&h) {
                matches.push((rows.clone(), h, i + 1));
                break;
            }
        }
    }
    if matches.len() != 1 {
        return Err(if matches.is_empty() {
            "Cycle summary header not found / 未找到有效循环汇总表表头"
        } else {
            "Multiple cycle summary sheets / 存在多个循环汇总工作表"
        }
        .into());
    }
    Ok(matches.remove(0))
}
pub fn recognizes(path: &Path) -> bool {
    // Route ambiguous summaries to analyze() so it can explain their errors.
    let Ok(sheets) = sections(path) else {
        return false;
    };
    sheets.iter().any(|(_, rows)| {
        rows.iter().take(100).any(|row| {
            let mut merged = Headers::default();
            for cell in row {
                if let Ok(h) = headers(std::slice::from_ref(cell)) {
                    if h.cycle.is_some() {
                        merged.cycle = h.cycle;
                    }
                    if h.dep.is_some() {
                        merged.dep = h.dep;
                    }
                    if h.strip.is_some() {
                        merged.strip = h.strip;
                    }
                    if h.ce.is_some() {
                        merged.ce = h.ce;
                    }
                }
            }
            candidate(&merged)
        })
    })
}
#[derive(Clone)]
struct Cycle {
    id: i64,
    dep: Option<f64>,
    strip: Option<f64>,
    ce: Option<f64>,
    issue: String,
}
fn num(row: &[String], col: Option<(usize, f64)>, percent: bool) -> Option<f64> {
    let (i, scale) = col?;
    let mut s = row.get(i)?.trim();
    if percent {
        if let Some(value) = s.strip_suffix('%').or_else(|| s.strip_suffix('％')) {
            s = value.trim();
        }
    }
    let n = s.parse::<f64>().ok()? * scale;
    if n.is_finite() {
        Some(n)
    } else {
        None
    }
}
pub fn analyze(path: &Path, opts: &Value, en: bool) -> Result<Value, String> {
    let (rows, h, start) = find_table(path)?;
    let mut cycles = Vec::new();
    for (index, row) in rows.iter().enumerate().skip(start) {
        let id = match num(row, h.cycle, false) {
            Some(x) => x,
            None if row.iter().all(|s| s.trim().is_empty()) => continue,
            None => {
                return Err(format!(
                    "Invalid cycle number at row {} / 循环号缺失或无效",
                    index + 1
                ))
            }
        };
        if id < 0. || id.fract() != 0. || id >= 9_007_199_254_740_991_f64 {
            return Err(
                "Cycle numbers must be non-negative integers / 循环序号必须是非负整数".into(),
            );
        }
        let dep = num(row, h.dep, false);
        let strip = num(row, h.strip, false);
        let mut ce = num(row, h.ce, true);
        let mut issues = Vec::new();
        if let (Some(d), Some(s)) = (dep, strip) {
            if d <= 0. {
                issues.push(if en {
                    "Plating capacity is not positive"
                } else {
                    "沉积容量不大于零"
                });
                ce = None;
            } else if s < 0. {
                issues.push(if en {
                    "Stripping capacity is negative"
                } else {
                    "剥离容量为负"
                });
                ce = None;
            } else {
                let numerator = 100. * s;
                if !numerator.is_finite() {
                    return Err("Capacity ratio exceeds numeric range / 容量比超出数值范围".into());
                }
                let calculated = numerator / d;
                if !calculated.is_finite() {
                    return Err("Capacity ratio exceeds numeric range / 容量比超出数值范围".into());
                }
                if ce.is_some_and(|v| {
                    (v - calculated).abs() > 0.05_f64.max(calculated.abs() * 0.001)
                }) {
                    issues.push(if en {
                        "Efficiency differs from the capacity ratio; using measured capacities"
                    } else {
                        "效率列与容量比不一致，已按实测容量计算"
                    });
                }
                ce = Some(calculated);
            }
        } else if ce.is_none() {
            issues.push(if en {
                "Capacity or efficiency is missing"
            } else {
                "容量或效率缺失"
            });
        } else if dep.is_some() || strip.is_some() {
            issues.push(if en {
                "One capacity is missing; using exported efficiency"
            } else {
                "一侧容量缺失，使用导出效率"
            });
        }
        if ce.is_some_and(|x| x < 0.) {
            issues.push(if en {
                "Efficiency is negative"
            } else {
                "效率为负"
            });
            ce = None;
        }
        if ce.is_some_and(|x| x > 100.) {
            issues.push(if en {
                "Efficiency exceeds 100%; review"
            } else {
                "效率大于 100%，需复核"
            });
        }
        cycles.push(Cycle {
            id: id as i64,
            dep,
            strip,
            ce,
            issue: issues.join("；"),
        });
    }
    if cycles.is_empty() {
        return Err("No cycle rows / 循环表没有有效循环行".into());
    }
    let skip = opts
        .get("activation")
        .and_then(Value::as_u64)
        .and_then(|n| usize::try_from(n).ok())
        .ok_or("Confirm activation count manually / 请手动确认活化圈数")?;
    let mut start = 0;
    let mut completed = 0usize;
    if skip > 0 {
        for (i, c) in cycles.iter().enumerate() {
            if c.ce.is_some() {
                completed += 1;
                if completed == skip {
                    start = i + 1;
                    break;
                }
            }
        }
        if completed < skip {
            return Err("Activation count exceeds verified complete cycles / 活化圈数超过可核实的完整循环数".into());
        }
    }
    let formal = &cycles[start..];
    if formal.is_empty() {
        return Err("No formal cycles / 没有正式循环".into());
    }
    let monotonic = formal.windows(2).all(|w| w[0].id < w[1].id);
    let first = formal[0].id;
    let mut x = Vec::new();
    let mut y = Vec::new();
    let mut audit = Vec::new();
    for (i, c) in formal.iter().enumerate() {
        let n = if monotonic {
            c.id - first + 1
        } else {
            (i + 1) as i64
        };
        audit.push(json!([
            n,
            c.id,
            Value::Null,
            Value::Null,
            c.dep,
            c.strip,
            c.ce,
            c.issue
        ]));
        if let Some(ce) = c.ce {
            x.push(n);
            y.push(ce);
        }
    }
    if x.is_empty() {
        return Err("No valid cycles / 无有效循环".into());
    }
    let mut onset = 0i64;
    unsafe {
        crate::cycling::es_cycle_onset(x.as_ptr(), y.as_ptr(), x.len(), &mut onset);
    }
    let mut result = json!({"params":{"activation":skip},"plots":[{"title":"CE","xlabel":"Cycle","ylabel":"CE (%)","series":[{"label":"CE","marker":"circle","width":0,"radius":2.2,"x":x,"y":y,"color":"#507fa9"}]}],"tables":[{"title":if en {"Cycles"} else {"循环记录"},"headers":["Cycle","ID","Dep. step","Strip step","Q dep (mAh)","Q strip (mAh)","CE (%)","Status"],"rows":audit}],"metrics":[[if en {"Activation"} else {"活化"},skip,""],[if en {"Valid"} else {"有效圈"},x.len(),""],[if en {"Formal"} else {"正式圈"},audit.len(),""],[if en {"Decline onset"} else {"下降起点"},if onset>0 {Some(onset)} else {None},""]]});
    if opts["_audit"] == true {
        result["audit"] = json!({"records":cycles.iter().enumerate().map(|(i,c)|json!([
            if i<start {Value::Null} else {audit[i-start][0].clone()},c.id,null,null,null,null,c.dep,c.strip,c.ce,null,c.issue
        ])).collect::<Vec<_>>()});
    }
    Ok(result)
}
