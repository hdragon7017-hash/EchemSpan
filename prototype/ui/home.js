"use strict";
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const paths = {
    tafel: "M3 8 C11 9 15 17 19 28 M19 28 C23 17 27 9 37 8",
    aurbach: "M3 27 L6 27 L6 8 L9 8 L9 26 L13 26 L13 8 L16 8 L16 25 L20 25 L20 8 L23 8 L23 24 L27 24 L27 8 L30 8 L30 23 L37 23",
    long_ce: "M3 10 L10 9 L17 10 L24 11 L29 14 L33 19 L37 28",
    cycle_profiles: "M3 28 C10 27 10 18 19 18 C27 18 29 9 37 8 M3 23 C10 22 12 14 19 14 C27 14 29 6 37 5",
    symmetric_cycle: "M3 17 L6 17 L6 6 L11 6 L11 27 L16 27 L16 6 L21 6 L21 27 L26 27 L26 6 L31 6 L31 27 L36 27",
    symmetric_rate: "M3 17 L7 17 L7 11 L11 11 L11 23 L15 23 L15 8 L19 8 L19 26 L23 26 L23 4 L27 4 L27 30 L31 30 L31 11 L37 11",
    full_cycling: "M3 8 C10 8 16 9 23 12 C30 15 33 17 37 21 M3 25 L13 25 L22 24 L30 24 L37 23",
    full_rate: "M3 8 L8 8 L8 12 L13 12 L13 16 L18 16 L18 20 L23 20 L23 25 L28 25 L28 9 L37 9"
  };
  function el(tag, cls, text) { const x=document.createElement(tag); if(cls)x.className=cls; if(text!==undefined)x.textContent=text; return x; }
  function button(text, cls, action, send) { const b=el("button",cls,text); b.type="button"; b.dataset.action=action; b.addEventListener("click",()=>send(action)); return b; }
  function glyph(key) {
    const s=document.createElementNS(NS,"svg"); s.setAttribute("viewBox","0 0 40 34"); s.setAttribute("aria-hidden","true");
    const grid=document.createElementNS(NS,"path"); grid.setAttribute("d","M3 3V30H38"); grid.setAttribute("class","mini-axis"); s.appendChild(grid);
    const line=document.createElementNS(NS,"path"); line.setAttribute("d",paths[key]||paths.long_ce); line.setAttribute("class","mini-line"); s.appendChild(line); return s;
  }
  const navPaths = {
    home:"M3 10.5 10 4l7 6.5 M5 9.5V17h10V9.5 M8 17v-5h4v5",
    files:"M3 6h6l2 2h6v8H3z M3 6V4h6l2 2",
    templates:"M3 4h14v12H3z M5 13l3-3 2 2 4-5",
    half:"M7 3h6 M8 3v5l-4 7a1.5 1.5 0 0 0 1.3 2h9.4a1.5 1.5 0 0 0 1.3-2l-4-7V3 M6.5 12h7",
    symmetric:"M3 6h14 M5 10h10 M3 14h14 M7 3v14 M13 3v14",
    full:"M4 6h12v10H4z M8 4h4 M7 10h3 M8.5 8.5v3 M12 10h2",
    common:"M3 14l4-5 3 3 5-7 M13 5h2v2"
  };
  function navIcon(key) {
    const svg=document.createElementNS(NS,"svg"), path=document.createElementNS(NS,"path");
    svg.setAttribute("viewBox","0 0 20 20"); svg.setAttribute("aria-hidden","true");
    path.setAttribute("d",navPaths[key]);svg.append(path);return svg;
  }
  window.mountHome = (root,config,send) => {
    const en=!!config.en, t=(zh,english)=>en?english:zh;
    root.replaceChildren(); root.className="home-shell";
    const side=el("aside","home-side"), logo=el("div","home-logo"), mark=el("span","home-logo-mark");
    const emblem=document.createElementNS(NS,'svg'), trace=document.createElementNS(NS,'path');
    emblem.setAttribute("viewBox","0 0 32 32");emblem.setAttribute("aria-hidden","true");
    trace.setAttribute("d","M3 17H8L12 6L17 26L21 12L24 17H29");
    emblem.append(trace);mark.append(emblem);
    logo.append(mark,el("span","home-logo-name","EchemSpan")); side.append(logo,el("div","side-caption",t("分析工作台","ANALYSIS WORKSPACE")));
    const nav=el("nav","side-nav"); nav.setAttribute("aria-label",t("主导航","Main navigation"));
    for(const [action,zh,english,icon] of [["home","工作台","Workbench","◫"],["files","数据文件","Data files","▤"],["templates","绘图模板","Plot templates","◇"],["half","半电池","Half-cell","◉"],["symmetric","对称电池","Symmetric cell","◈"],["full","全电池","Full cell","▥"],["common","通用方法","General methods","⌁"]]) {
      const b=button("", "side-item"+(action==="home"?" active":""),action,send), i=el("span","side-icon"); i.append(navIcon(action)); b.append(i,el("span","",t(zh,english))); if(action==="home")b.setAttribute("aria-current","page"); nav.append(b);
    }
    side.append(nav); const foot=el("div","side-bottom");
    if(config.native)foot.append(button(t("科研数据隐私","Research privacy"),"side-item","privacy",send));
    foot.append(button(t("帮助与说明","Help"),"side-item","help",send));
    side.append(foot);
    const content=el("section","home-content"), top=el("header","home-top"), title=el("div","home-title"); title.append(el("h1","",t("工作台","Workbench")));
    const actions=el("div","top-actions"); actions.append(window.appearanceControl(en),button(en?"中文":"EN","language","language",send),config.native?button(t("导入文件夹","Import folder"),"outline","folder",send):button(t("经典项目","Classic project"),"outline","project",send),button(t("打开项目","Open project"),"outline","native-project",send)); top.append(title,actions); content.append(top);
    const scroll=el("div","home-scroll"), hero=el("section","hero"), heroCopy=el("div","hero-copy");
    const description=el("div","hero-description");
    description.append(el("h2","",t("将实验文件拖到窗口中","Drop experiment files here")),el("p","hero-formats","NDAX  /  CEX  /  TXT  /  CSV  /  XLSX"));
    const pick=button(t("＋  导入数据","＋  Import data"),"hero-button","import",send);
    pick.title=t("导入一个或多个文件 (Ctrl+O)","Import one or more files (Ctrl+O)");
    heroCopy.append(description,pick);hero.append(heroCopy);scroll.append(hero);
    const heading=el("div","section-heading"), sectionTitle=el("div","section-title"); sectionTitle.append(el("h2","",t("分析方法","Analysis methods")),el("p","",t("可按方法导入数据，也可批量导入文件夹","Choose a method or import a folder."))); heading.append(sectionTitle,button(t("数据文件","Data files")+(config.count?`  ${config.count}`:""),"text-button","files",send)); scroll.append(heading);
    const cards=el("div","method-grid");
    for(const [route,name,caption,formats] of config.methods){const b=button("","method-card",route,send), head=el("div","card-head"), icon=el("div","card-icon"); icon.append(glyph(route)); head.append(icon,el("span","card-arrow","↗")); b.append(head,el("strong","card-title",name),el("span","card-caption",caption),el("span","card-formats",route==="long_ce"?"NDAX / CEX / CSV / XLSX":route==="tafel"?formats:route!=="aurbach"?"NDAX / LAND CEX":"Neware NDAX")); cards.append(b);}
    scroll.append(cards); const quick=el("div","quick-row"); quick.append(el("span","quick-title",t("快捷操作","QUICK ACTIONS")),button(t("Tafel 批量分析","Tafel batch"),"quick-button","native-batch",send),button(t("打开合成示例","Open demo"),"quick-button","demo",send),button(t("绘图模板","Plot templates"),"quick-button","templates",send)); scroll.append(quick); content.append(scroll); root.append(side,content);
  };
})();
