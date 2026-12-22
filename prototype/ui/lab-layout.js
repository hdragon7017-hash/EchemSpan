'use strict';
// Both layouts own the same DOM controls, graph and result arrays.
(function(root){
  const fileName=p=>String(p).split(/[\\/]/).pop();
  const key='echemspan.layout.v1';
  const labelOf=item=>item.metadata?.sample_name?.trim()||fileName(item.path);
  const statusOf=item=>item.pending?.status==='待计算'?'pending':item.error||item.pending?'failed':'ok';
  function matching(items,text,filter){
    const q=text.trim().toLowerCase(),indices=[];
    items.forEach((item,i)=>{
      if(filter&&statusOf(item)!==filter)return;
      if(q&&![labelOf(item),fileName(item.path),item.metadata?.test_conditions,item.error]
          .some(v=>v&&String(v).toLowerCase().includes(q)))return;
      indices.push(i);
    });
    return indices;
  }
  function resultRows(items,indices,t){
    const columns=new Map();
    for(const i of indices)for(const [name,,unit] of items[i].data?.metrics||[]){
      const k=JSON.stringify([name,unit]);if(!columns.has(k))columns.set(k,unit?name+' ('+unit+')':name);
    }
    return {headers:[t('样品','Sample'),t('状态','Status'),...columns.values()],row(i){
      const item=items[indices[i]],status=statusOf(item),v=new Map();
      for(const [name,value,unit] of item.data?.metrics||[])v.set(JSON.stringify([name,unit]),value);
      return [labelOf(item),status==='ok'?t('已分析','Analyzed'):status==='pending'?t('待计算','Pending'):t('待核验','Check input'),
        ...Array.from(columns.keys(),k=>v.get(k)??null)];
    },length:indices.length};
  }
  function bind({root:lab,route,state,config,t,run,choose,el,btn,fmt,icon}){
    const body=lab.querySelector('.body'),aside=body.querySelector('aside'),form=aside.querySelector('form');
    const list=aside.querySelector('.sample-list'),status=aside.querySelector('.status');
    const button=(caption,fn,cls)=>{const b=btn(caption,fn,cls);b.title=caption;return b;};
    const toggle=icon(button('',()=>switchTo(!classic,true),'layout-switch'),'M3 4h18v16H3zM9 4v16M9 14h12');
    const caption=el('span',t('经典布局','Classic view'));toggle.append(caption);
    lab.querySelector('.bar .fill').after(toggle);
    const inspector=el('section',null,'lab-inspector');
    const search=el('input',null,'sample-search'),filter=el('select'),filters=el('div',null,'sample-filters');
    search.type='search';search.placeholder=t('查找样品','Find sample');search.setAttribute('aria-label',search.placeholder);
    filter.setAttribute('aria-label',t('按状态筛选','Filter by status'));
    for(const [id,zh,en] of [['','全部状态','All statuses'],['ok','已分析','Analyzed'],['pending','待计算','Pending'],['failed','待核验','Check input']])filter.add(new Option(t(zh,en),id));
    filters.append(search,filter);list.before(filters);
    const shortcuts=el('div',null,'lab-shortcuts');
    const commands=route==='tafel'?[['metadata','实验信息','Metadata'],['presets','拟合模板','Fit presets'],['trend','趋势分组','Trends'],['rawExcel','区间导出','Range export']]:
      [['compare','多样品叠图','Compare'],['book','完整工程','All graphs']];
    for(const [id,zh,en] of [...commands,['publication','论文图','Paper figure'],['exports','导出预览','Previews']]){
      const b=button(t(zh,en),()=>run(id));b.dataset.command=id;shortcuts.append(b);
    }
    const detail=el('div',null,'selection-detail');
    inspector.append(shortcuts,detail);
    const dock=el('section',null,'record-dock'),toolbar=el('div',null,'record-tools'),grid=el('div',null,'record-grid');
    const dataSet=el('select'),indicator=el('output'),count=el('span',null,'sample-count');
    dataSet.setAttribute('aria-label',t('下方数据表','Results table'));
    let classic=false,page=0,indices=[],lastItem,tableIndex=0;
    const step=80,prev=button('‹',()=>{page--;draw();}),next=button('›',()=>{page++;draw();});
    prev.title=t('上一页','Previous page');next.title=t('下一页','Next page');
    const collapse=button('',()=>{lab.classList.toggle('records-folded');updateButtons();});
    const inspect=button('',()=>{lab.classList.toggle('inspector-folded');updateButtons();});
    const expand=button('',()=>{lab.classList.toggle('records-tall');lab.classList.remove('records-folded');updateButtons();});
    const actions=el('div',null,'record-actions');
    actions.append(prev,next,expand,collapse,inspect);
    toolbar.append(dataSet,count,indicator,actions);dock.append(toolbar,grid);body.append(inspector,dock);
    function updateButtons(){
      const folded=lab.classList.contains('records-folded');
      collapse.textContent=folded?t('显示表格','Show table'):t('收起表格','Hide table');
      inspect.textContent=lab.classList.contains('inspector-folded')?t('显示参数','Show settings'):t('收起参数','Hide settings');
      expand.textContent=lab.classList.contains('records-tall')&&!folded?t('还原','Restore'):t('展开','Expand');
      for(const b of [collapse,inspect,expand])b.title=b.textContent;
      for(const b of [prev,next,expand,indicator])b.hidden=folded;
    }
    function draw(){
      if(!classic)return;
      const table=el('table'),head=el('thead'),hr=el('tr'),rows=el('tbody');
      const source=tableIndex?state.items[state.active]?.data?.tables[tableIndex-1]:null;
      const info=source?{headers:source.headers,row:i=>source.rows[i],length:source.rows.length}:resultRows(state.items,indices,t);
      for(const name of info.headers)hr.append(el('th',name));
      head.append(hr);table.append(head,rows);
      page=Math.max(0,Math.min(page,Math.ceil(info.length/step)-1));
      const start=page*step,end=Math.min(start+step,info.length);
      for(let i=start;i<end;i++){
        const tr=el('tr'),values=info.row(i);
        values.forEach((v,k)=>{
          const cell=el('td',fmt(v));cell.title=String(v??'');
          if(!source&&k===0){
            const idx=indices[i],b=button(v,()=>choose(idx));
            b.title=state.items[idx].path;cell.replaceChildren(b);
            tr.classList.toggle('current',idx===state.active);
            tr.onclick=event=>{if(!event.target.closest('button'))choose(idx);};
          }
          if(!source&&k===1&&state.items[indices[i]].error){cell.className='error';cell.title=state.items[indices[i]].error;}
          tr.append(cell);
        });
        rows.append(tr);
      }
      grid.replaceChildren(table);
      if(!info.length)grid.append(el('div',t('暂无匹配记录','No matching records'),'no-records'));
      grid.scrollTop=0;
      indicator.textContent=(info.length?start+1:0)+'–'+end+' / '+info.length;
      count.textContent=source?labelOf(state.items[state.active]):'';
      prev.disabled=!page;next.disabled=end>=info.length;
      updateButtons();
    }
    function applyFilter(reveal=false){
      if(!classic)return;
      indices=matching(state.items,search.value,filter.value);
      const visible=new Set(indices);
      Array.from(list.children).forEach((b,i)=>{if(b.tagName==='BUTTON')b.hidden=!visible.has(i);});
      if(reveal&&!tableIndex)page=Math.floor(Math.max(0,indices.indexOf(state.active))/step);
      draw();
    }
    function refresh(){
      if(!classic)return;
      const item=state.items[state.active],tables=item?.data?.tables||[];
      if(lastItem!==item){lastItem=item;page=0;}
      if(tableIndex>tables.length)tableIndex=0;
      dataSet.replaceChildren(new Option(t('批量结果','Batch results'),'0'),...tables.map((a,i)=>new Option(a.title,String(i+1))));
      dataSet.value=String(tableIndex);
      detail.replaceChildren();
      if(item){
        const path=el('div',fileName(item.path));path.title=item.path;
        detail.append(el('strong',labelOf(item)),path);
        if(item.metadata?.test_conditions)detail.append(el('div',item.metadata.test_conditions));
      }
      for(const [i,b] of Array.from(list.children).entries()){
        if(b.tagName==='BUTTON'&&state.items[i])b.lastChild.textContent=labelOf(state.items[i]);
      }
      applyFilter(true);
    }
    dataSet.onchange=()=>{tableIndex=Number(dataSet.value);page=0;draw();};
    search.oninput=filter.onchange=()=>{page=0;applyFilter();};
    function switchTo(enabled,persist){
      classic=enabled;lab.classList.toggle('classic-layout',enabled);
      toggle.setAttribute('aria-pressed',String(enabled));
      toggle.title=enabled?t('切换到标准布局','Switch to standard layout'):t('切换到经典布局','Switch to classic layout');
      toggle.setAttribute('aria-label',toggle.title);
      if(enabled){inspector.insertBefore(form,shortcuts);refresh();}
      else{
        aside.insertBefore(form,status);
        for(const [i,b] of Array.from(list.children).entries()){
          b.hidden=false;
          if(b.tagName==='BUTTON'&&state.items[i])b.lastChild.textContent=fileName(state.items[i].path);
        }
        grid.replaceChildren();
      }
      if(persist){
        config.classicLayout=enabled;
        if(!config.probe)try{localStorage.setItem(key,enabled?'classic':'standard');}catch{}
      }
    }
    function shortcut(e){
      if(!classic||!e.altKey||!['ArrowUp','ArrowDown'].includes(e.key))return;
      e.preventDefault();
      const i=indices.indexOf(state.active),delta=e.key==='ArrowUp'?-1:1;
      const target=indices[i<0?0:i+delta];
      if(target!=null){choose(target);list.querySelector('.selected')?.scrollIntoView({block:'nearest'});}
    }
    function probe(){
      const before=classic;
      if(!before)switchTo(true,false);
      const testTable=state.items[state.active]?.data?.tables[0];
      const rows=grid.querySelectorAll('tbody tr').length;
      const values={rows,active:state.active,form:form.parentElement===inspector,
        width:lab.querySelector('.result').clientWidth,overflow:lab.scrollWidth>lab.clientWidth+1};
      if(testTable){
        dataSet.value='1';dataSet.onchange();
        values.detail=grid.querySelectorAll('tbody tr').length;
        if(values.detail!==Math.min(step,testTable.rows.length))throw Error('Detail mismatch');
        dataSet.value='0';dataSet.onchange();
      }
      if(!values.form||rows!==Math.min(step,state.items.length)||values.width<280||values.overflow)throw Error('Classic layout check '+JSON.stringify(values));
      for(const b of [inspect,collapse,expand]){b.click();b.click();}
      if(!before)switchTo(false,false);
      return values;
    }
    let initial=!!config.classicLayout;
    if(config.classicLayout==null&&!config.probe)try{initial=localStorage.getItem(key)==='classic';}catch{}
    switchTo(initial,false);
    return {refresh,shortcut,probe,get classic(){return classic;}};
  }
  root.LabLayout={bind,matching,resultRows,statusOf};
  if(typeof module!=='undefined')module.exports=root.LabLayout;
})(typeof window==='undefined'?globalThis:window);
