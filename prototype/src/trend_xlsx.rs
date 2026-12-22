//! Native trend workbook. Recalculate only summaries from the frozen records,
//! so data, omissions and reference comparisons all describe the same request.
use super::{arr, col, Book};
use serde_json::{json, Value};
use std::{
    collections::{HashMap, HashSet},
    io::Write,
};

fn open(book: &mut Book, title: &str, headers: &[&str]) -> Result<(), String> {
    book.start(title.into())?;
    book.row(
        1,
        &headers.iter().map(|s| Value::from(*s)).collect::<Vec<_>>(),
    )
}
fn end(book: &mut Book, rows: usize, columns: usize) -> Result<(), String> {
    write!(
        book.zip,
        "</sheetData><autoFilter ref=\"A1:{}{}\"/></worksheet>",
        col(columns),
        rows
    )
    .map_err(|e| e.to_string())
}
fn id(item: &Value) -> Result<&str, String> {
    item["record"]["record_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or("Missing record ID".into())
}
pub(super) fn build(request: &Value) -> Result<Vec<u8>, String> {
    let en = request["en"] == true;
    let tr = |zh: &'static str, eng: &'static str| if en { eng } else { zh };
    let analysis = crate::trend::analyze(request)?;
    let settings = &analysis["settings"];
    let metric = match settings["metric"].as_str() {
        Some("density") => tr("电流密度 (mA cm^-2)", "Current density (mA cm^-2)"),
        Some("log_density") => tr(
            "log10(电流密度 / mA cm^-2)",
            "log10(Current density / mA cm^-2)",
        ),
        Some("potential") => tr("平衡/腐蚀电位 (V)", "Equilibrium/corrosion potential (V)"),
        Some("beta_anodic") => tr(
            "阳极 Tafel beta_a (mV dec^-1)",
            "Anodic Tafel beta_a (mV dec^-1)",
        ),
        Some("beta_cathodic") => tr(
            "阴极 Tafel beta_c (mV dec^-1)",
            "Cathodic Tafel beta_c (mV dec^-1)",
        ),
        _ => return Err("Invalid metric".into()),
    };
    let mut b = Book::new();
    b.styled = true;
    let inputs = arr(request, "inputs")?;
    let mut reasons = HashMap::new();
    for pair in arr(&analysis, "excluded")? {
        reasons.insert(id(&pair[0])?, &pair[1]);
    }
    let mut seen = HashSet::new();
    open(
        &mut b,
        tr("输入与溯源", "Inputs and Provenance"),
        &[
            "Record ID",
            "Source path",
            "Sample label",
            "Group",
            "Numeric X",
            "Requested include",
            "Actually included",
            "Usable",
            "Omission reason",
            "Status",
            "Area (cm²)",
            "Cathodic range low (V)",
            "Cathodic range high (V)",
            "Anodic range low (V)",
            "Anodic range high (V)",
            "Cathodic slope (dec/V)",
            "Anodic slope (dec/V)",
            "j (mA cm^-2)",
            "log10(j)",
            "Potential (V)",
            "Cathodic R²",
            "Anodic R²",
            "Experiment date",
            "Test conditions",
            "Reference electrode",
            "Notes",
        ],
    )?;
    for (i, item) in inputs.iter().enumerate() {
        let key = id(item)?;
        if !seen.insert(key) {
            return Err("Duplicate trend record ID".into());
        }
        let rec = &item["record"];
        let reason = reasons.get(key);
        let label = item["label"]
            .as_str()
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| rec["sample_name"].as_str().unwrap_or(""));
        let group = item["group"]
            .as_str()
            .filter(|s| !s.is_empty())
            .unwrap_or(key);
        let row = json!([
            key,
            rec["source_path"],
            label,
            group,
            item["numeric_x"],
            item["include"].as_bool().unwrap_or(true),
            reason.is_none(),
            rec["reason"].as_str().unwrap_or("").is_empty(),
            reason,
            rec["status"],
            rec["area_cm2"],
            rec["cathodic_range_v"][0],
            rec["cathodic_range_v"][1],
            rec["anodic_range_v"][0],
            rec["anodic_range_v"][1],
            rec["cathodic_slope"],
            rec["anodic_slope"],
            rec["density_ma_cm2"],
            rec["log_density"],
            rec["potential_v"],
            rec["cathodic_r_squared"],
            rec["anodic_r_squared"],
            rec["experiment_date"],
            rec["test_conditions"],
            rec["reference_electrode"],
            rec["notes"]
        ]);
        b.row(i + 2, row.as_array().unwrap())?;
    }
    end(&mut b, inputs.len() + 1, 26)?;
    let summaries = arr(&analysis, "summaries")?;
    open(
        &mut b,
        tr("趋势汇总", "Trend Summary"),
        &[
            "Summary key",
            "Group",
            "X",
            "n",
            &format!("{metric} mean"),
            "Metric sample SD",
            "Density mean (mA cm^-2)",
            "Density sample SD",
            "Density CV (%)",
            "mean[log10(j)]",
            "log10(mean[j])",
            "j/jref",
            "Relative change (%)",
            "IE (%)",
            "IP (dB)",
        ],
    )?;
    for (i, s) in summaries.iter().enumerate() {
        let c = &analysis["comparisons"][s["key"].as_str().unwrap()];
        let row = json!([
            s["key"],
            s["group"],
            s["x"],
            s["count"],
            s["mean"],
            s["sample_sd"],
            s["density_mean"],
            s["density_sample_sd"],
            s["density_cv_percent"],
            s["log_density_mean"],
            s["log_of_density_mean"],
            c["ratio"],
            c["relative_change_percent"],
            c["ie_percent"],
            c["ip_db"]
        ]);
        b.row(i + 2, row.as_array().unwrap())?;
    }
    end(&mut b, summaries.len() + 1, 15)?;
    let fits = arr(&analysis, "regressions")?;
    open(
        &mut b,
        tr("描述性回归", "Descriptive Regression"),
        &[
            "Group",
            "Slope",
            "Intercept",
            "R²",
            "Number of group-points",
        ],
    )?;
    for (i, r) in fits.iter().enumerate() {
        let row = json!([
            r["group"],
            r["slope"],
            r["intercept"],
            r["r_squared"],
            r["count"]
        ]);
        b.row(i + 2, row.as_array().unwrap())?;
    }
    end(&mut b, fits.len() + 1, 5)?;
    open(
        &mut b,
        tr("方法与设置", "Methods and Settings"),
        &[tr("项目", "Item"), tr("内容", "Value")],
    )?;
    let semantic = if settings["semantic"] == "corrosion" {
        tr("腐蚀电流密度 jcorr", "Corrosion current density jcorr")
    } else {
        tr("交换电流密度 j0", "Exchange current density j0")
    };
    let reference = request["baseline_key"]
        .as_str()
        .filter(|s| !s.is_empty())
        .unwrap_or(tr("未选择", "Not selected"));
    let methods=[
        (tr("分析语义","Analysis type"),json!(semantic)),
        (tr("指标","Metric"),json!(metric)),
        (tr("横轴模式","X-axis mode"),settings["mode"].clone()),
        (tr("横轴名称","X-axis label"),settings["x_label"].clone()),
        (tr("R² 筛选","R² filter"),settings["exclude_low_r_squared"].clone()),
        (tr("R² 阈值","R² threshold"),settings["r_squared_threshold"].clone()),
        (tr("对数 Y 轴","Logarithmic Y axis"),settings["log_y"].clone()),
        (tr("描述性线性回归","Descriptive linear regression"),settings["descriptive_regression"].clone()),
        (tr("基准 summary key","Reference summary key"),json!(reference)),
        (tr("重复处理","Replicates"),json!(tr(
            "组名相同的样品合并。数值横轴下还要求 X 相同。均值为算术均值，SD 为样本标准差 (ddof=1)。",
            "Replicates share a group and, for numeric axes, the same X. Arithmetic means and sample SD (ddof=1) are reported."))),
        (tr("对比","Comparison"),json!(tr(
            "比值及相对变化基于电流密度。腐蚀语义下 IE=(1-j/jref)×100%，IP=10log10(jref/j) dB。保留负 IE。",
            "Ratios and relative changes use current density. For corrosion IE=(1-j/jref)×100% and IP=10log10(jref/j) dB. Negative IE is retained."))),
        (tr("解释边界","Interpretation"),json!(tr(
            "j0 不直接表示腐蚀严重程度。仅在同一腐蚀体系和可比条件下解释 jcorr。未计算腐蚀速率、机理或显著性。",
            "j0 does not measure corrosion severity. Interpret jcorr within a comparable corrosion system. No rate, mechanism or significance is inferred."))),
        (tr("数据来源","Data provenance"),json!(tr(
            "来源、面积、拟合范围、斜率和 R² 见“输入与溯源”。未附原始路径的便携项目仅记录文件名。",
            "See Inputs and Provenance for sources, areas, fit bounds, slopes and R². Portable samples without source paths are identified by filename."))),
        (tr("不确定度","Uncertainty"),json!(tr(
            "误差线和 SD 为样本标准差 (ddof=1)。对比值为点估计，未传播基准或样品的不确定度。",
            "Error bars show sample SD (ddof=1). Ratios, IE and IP are point estimates without uncertainty propagation."))),
        (tr("方法参考","Method references"),json!("https://www.nature.com/articles/s41529-024-00435-z；https://pmc.ncbi.nlm.nih.gov/articles/PMC10537565/")),
    ];
    for (i, (label, v)) in methods.iter().enumerate() {
        b.row(i + 2, &[json!(label), v.clone()])?;
    }
    end(&mut b, methods.len() + 1, 2)?;
    b.finish()
}
