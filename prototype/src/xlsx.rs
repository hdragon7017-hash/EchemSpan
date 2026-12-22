#[path = "trend_xlsx.rs"]
mod trend_xlsx;
use serde_json::{json, Value};
use std::io::{Cursor, Write};
use zip::{write::SimpleFileOptions, CompressionMethod, ZipWriter};

const MAX_ROWS: usize = 1_048_576;
const MAX_COLS: usize = 16_384;
fn xml(s: &str) -> String {
    s.chars()
        .filter(|c| matches!(*c, '\u{9}' | '\u{a}' | '\u{d}') || *c >= '\u{20}')
        .flat_map(|c| match c {
            '&' => "&amp;".chars().collect::<Vec<_>>(),
            '<' => "&lt;".chars().collect(),
            '>' => "&gt;".chars().collect(),
            '"' => "&quot;".chars().collect(),
            '\'' => "&apos;".chars().collect(),
            _ => vec![c],
        })
        .collect()
}
fn col(mut n: usize) -> String {
    let mut s = String::new();
    while n > 0 {
        n -= 1;
        s.insert(0, (b'A' + (n % 26) as u8) as char);
        n /= 26;
    }
    s
}
fn cell(v: &Value, r: usize, c: usize) -> Result<String, String> {
    let at = format!("{}{}", col(c + 1), r);
    Ok(match v {
        Value::Null => String::new(),
        Value::Bool(b) => format!("<c r=\"{at}\" t=\"b\"><v>{}</v></c>", u8::from(*b)),
        Value::Number(n) => format!("<c r=\"{at}\"><v>{n}</v></c>"),
        _ => {
            let text = match v {
                Value::String(s) => s.clone(),
                _ => v.to_string(),
            };
            if text.encode_utf16().count() > 32767 {
                return Err("Excel cell exceeds 32767 characters".into());
            }
            format!(
                "<c r=\"{at}\" t=\"inlineStr\"><is><t xml:space=\"preserve\">{}</t></is></c>",
                xml(&text)
            )
        }
    })
}
struct Book {
    zip: ZipWriter<Cursor<Vec<u8>>>,
    names: Vec<String>,
    styled: bool,
}
impl Book {
    fn new() -> Self {
        Self {
            zip: ZipWriter::new(Cursor::new(Vec::new())),
            names: Vec::new(),
            styled: false,
        }
    }
    fn start(&mut self, name: String) -> Result<(), String> {
        self.names.push(name);
        let n = self.names.len();
        self.zip
            .start_file(
                format!("xl/worksheets/sheet{n}.xml"),
                SimpleFileOptions::default().compression_method(CompressionMethod::Deflated),
            )
            .map_err(|e| e.to_string())?;
        let widths = match (self.styled, n) {
            (true, 1) => {
                r#"<col min="1" max="1" width="16" customWidth="1"/><col min="2" max="2" width="48" customWidth="1"/><col min="3" max="26" width="27" customWidth="1"/>"#
            }
            (true, 2) => {
                r#"<col min="1" max="4" width="23" customWidth="1"/><col min="5" max="5" width="48" customWidth="1"/><col min="6" max="15" width="28" customWidth="1"/>"#
            }
            (true, 4) => {
                r#"<col min="1" max="1" width="32" customWidth="1"/><col min="2" max="2" width="48" customWidth="1"/>"#
            }
            _ => r#"<col min="1" max="8" width="22" customWidth="1"/>"#,
        };
        write!(self.zip,"<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\"><sheetViews><sheetView workbookViewId=\"0\"><pane ySplit=\"1\" topLeftCell=\"A2\" activePane=\"bottomLeft\" state=\"frozen\"/></sheetView></sheetViews><cols>{widths}</cols><sheetData>").map_err(|e|e.to_string())
    }
    fn row(&mut self, n: usize, vals: &[Value]) -> Result<(), String> {
        if n > MAX_ROWS || vals.len() > MAX_COLS {
            return Err("Excel worksheet row or column limit exceeded".into());
        }
        write!(self.zip, "<row r=\"{n}\">").map_err(|e| e.to_string())?;
        for (i, v) in vals.iter().enumerate() {
            let mut value = cell(v, n, i)?;
            if self.styled && !value.is_empty() {
                if n == 1 {
                    value.insert_str(2, r#" s="1""#);
                } else if self.names.len() == 4 && i == 1 {
                    value.insert_str(2, r#" s="2""#);
                }
            }
            self.zip
                .write_all(value.as_bytes())
                .map_err(|e| e.to_string())?;
        }
        self.zip.write_all(b"</row>").map_err(|e| e.to_string())
    }
    fn end(&mut self) -> Result<(), String> {
        self.zip
            .write_all(b"</sheetData></worksheet>")
            .map_err(|e| e.to_string())
    }
    fn part(&mut self, name: &str, text: &str) -> Result<(), String> {
        self.zip
            .start_file(
                name,
                SimpleFileOptions::default().compression_method(CompressionMethod::Deflated),
            )
            .map_err(|e| e.to_string())?;
        self.zip
            .write_all(text.as_bytes())
            .map_err(|e| e.to_string())
    }
    fn finish(mut self) -> Result<Vec<u8>, String> {
        let mut sheets = String::new();
        let mut rels = String::new();
        let mut types = String::new();
        for (i, name) in self.names.iter().enumerate() {
            let n = i + 1;
            sheets += &format!(
                "<sheet name=\"{}\" sheetId=\"{n}\" r:id=\"rId{n}\"/>",
                xml(name)
            );
            rels+=&format!("<Relationship Id=\"rId{n}\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet\" Target=\"worksheets/sheet{n}.xml\"/>");
            types+=&format!("<Override PartName=\"/xl/worksheets/sheet{n}.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml\"/>");
        }
        if self.styled {
            types += r#"<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>"#;
            rels += r#"<Relationship Id="styles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>"#;
            self.part("xl/styles.xml",r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="12"/><name val="Times New Roman"/></font><font><b/><sz val="12"/><name val="Times New Roman"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"#)?;
        }
        self.part("[Content_Types].xml",&format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?><Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Override PartName=\"/xl/workbook.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml\"/>{types}</Types>"))?;
        self.part("_rels/.rels","<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>")?;
        self.part("xl/_rels/workbook.xml.rels",&format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">{rels}</Relationships>"))?;
        self.part("xl/workbook.xml",&format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?><workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\"><sheets>{sheets}</sheets></workbook>"))?;
        Ok(self.zip.finish().map_err(|e| e.to_string())?.into_inner())
    }
}
fn arr<'a>(v: &'a Value, k: &str) -> Result<&'a Vec<Value>, String> {
    v.get(k)
        .and_then(Value::as_array)
        .ok_or_else(|| format!("Missing array: {k}"))
}
pub fn workbook(payload: &Value) -> Result<Vec<u8>, String> {
    if payload["route"] == "tafel_trend" {
        return trend_xlsx::build(&payload["trend"]);
    }
    let samples = arr(payload, "samples")?;
    if samples.is_empty() {
        return Err("No samples".into());
    }
    let mut b = Book::new();
    b.start("Summary".into())?;
    b.row(
        1,
        &[
            json!("Sample"),
            json!("Method"),
            json!("Type"),
            json!("Name"),
            json!("Value"),
            json!("Unit"),
        ],
    )?;
    let mut row = 1;
    for sample in samples {
        let name = sample
            .get("name")
            .and_then(Value::as_str)
            .ok_or("Missing sample name")?;
        let data = sample.get("data").ok_or("Missing data")?;
        for m in arr(data, "metrics")? {
            let m = m.as_array().ok_or("Invalid metric")?;
            if m.len() != 3 {
                return Err("Invalid metric".into());
            }
            row += 1;
            b.row(
                row,
                &[
                    json!(name),
                    payload["route"].clone(),
                    json!("Metric"),
                    m[0].clone(),
                    m[1].clone(),
                    m[2].clone(),
                ],
            )?;
        }
        for (kind, obj) in [
            ("Applied options", &sample["options"]),
            ("Parameters", &data["params"]),
            ("Experiment", &sample["metadata"]),
        ] {
            if let Some(params) = obj.as_object() {
                for (k, v) in params {
                    row += 1;
                    b.row(
                        row,
                        &[
                            json!(name),
                            payload["route"].clone(),
                            json!(kind),
                            json!(k),
                            v.clone(),
                        ],
                    )?;
                }
            }
        }
    }
    b.end()?;
    b.start("Index".into())?;
    b.row(
        1,
        &[json!("Sample"), json!("Sheet prefix"), json!("Contents")],
    )?;
    let mut index = 1;
    for (si, sample) in samples.iter().enumerate() {
        for (key, tag) in [("tables", "T"), ("plots", "P")] {
            for (i, item) in arr(&sample["data"], key)?.iter().enumerate() {
                index += 1;
                b.row(
                    index,
                    &[
                        sample["name"].clone(),
                        json!(format!("S{}_{tag}{}_", si + 1, i + 1)),
                        item["title"].clone(),
                    ],
                )?;
            }
        }
    }
    b.end()?;
    for (si, sample) in samples.iter().enumerate() {
        let data = &sample["data"];
        for (ti, table) in arr(data, "tables")?.iter().enumerate() {
            let headers = arr(table, "headers")?;
            let rows = arr(table, "rows")?;
            if rows.is_empty() {
                b.start(format!("S{}_T{}_1", si + 1, ti + 1))?;
                b.row(1, headers)?;
                b.end()?;
            }
            for (chunk, part) in rows.chunks(MAX_ROWS - 1).enumerate() {
                b.start(format!("S{}_T{}_{}", si + 1, ti + 1, chunk + 1))?;
                b.row(1, headers)?;
                for (i, r) in part.iter().enumerate() {
                    b.row(i + 2, r.as_array().ok_or("Invalid table row")?)?;
                }
                b.end()?;
            }
        }
        for (pi, plot) in arr(data, "plots")?.iter().enumerate() {
            let mut count = 0usize;
            let mut chunk = 0usize;
            for series in arr(plot, "series")? {
                let xs = arr(series, "x")?;
                let ys = arr(series, "y")?;
                if xs.len() != ys.len() {
                    return Err("Curve X/Y length mismatch".into());
                }
                for (x, y) in xs.iter().zip(ys) {
                    if count == 0 {
                        chunk += 1;
                        b.start(format!("S{}_P{}_{}", si + 1, pi + 1, chunk))?;
                        b.row(
                            1,
                            &[
                                json!("Series"),
                                json!("Cycle"),
                                json!("Axis"),
                                plot["xlabel"].clone(),
                                plot["ylabel"].clone(),
                                plot["rightLabel"].clone(),
                            ],
                        )?;
                    }
                    b.row(
                        count + 2,
                        &[
                            series["label"].clone(),
                            series["cycle"].clone(),
                            json!(series["axis"].as_u64().unwrap_or(0)),
                            x.clone(),
                            if series["axis"] == 1 {
                                Value::Null
                            } else {
                                y.clone()
                            },
                            if series["axis"] == 1 {
                                y.clone()
                            } else {
                                Value::Null
                            },
                        ],
                    )?;
                    count += 1;
                    if count == MAX_ROWS - 1 {
                        b.end()?;
                        count = 0;
                    }
                }
            }
            if count > 0 {
                b.end()?;
            }
        }
    }
    b.finish()
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_mismatch() {
        let p = json!({"route":"x","samples":[{"name":"x","data":{"metrics":[],"tables":[],"plots":[{"series":[{"x":[1],"y":[]}]}]}}]});
        assert!(workbook(&p).is_err());
    }
    #[test]
    fn safe_text() {
        assert!(!cell(&json!("=1+1"), 1, 0).unwrap().contains("<f>"));
        assert_eq!(col(16384), "XFD");
    }
}
