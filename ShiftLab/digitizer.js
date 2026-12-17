// Coordinates always refer to the displayed page, in [0,1], with y increasing downwards.
// Keeping only a weak reference prevents images from leaking into analysis requests and exports.
const scanEditor=(()=>{
 const dialog=$('dig'),can=$('scan'),ctx=can.getContext('2d'),saved=new WeakMap();
 const cap=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
 const norm=(a,b)=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];
 let session,s,screen,detail,dragging,space=false,pageBusy=false,renderId=0,traceId=0,renderTimer,traceTimer,frame;
 const empty=()=>({pts:[],masks:[],resolution:8192,threshold:155,traceMode:"baseline",grayOnly:false,l:'10',r:'0',sel:-1,edit:-1,
    tool:'point',zoom:1,cx:.5,cy:.5,undo:[],line:null,hint:''});
 const btns=[...dialog.querySelectorAll('[data-tool]')],steps=[...dialog.querySelectorAll('[data-step]')];
 async function decode(r){
    const im=new Image(); im.src=r.url; await im.decode();
    const {url,...rest}=r;return {...rest,im};
 }
 function view(){
    const W=can.clientWidth,H=can.clientHeight;
    const scale=Math.min(Math.max(1,W-20)/screen.width,Math.max(1,H-20)/screen.height)*s.zoom;
    const w=scale*screen.width,h=scale*screen.height;
    const bound=(center,page,frame)=>page<=frame ? .5 : cap(center,(frame/2-10)/page,1-(frame/2-10)/page);
    s.cx=bound(s.cx,w,W);s.cy=bound(s.cy,h,H);
    return {W,H,w,h,x:W/2-s.cx*w,y:H/2-s.cy*h};
 }
 function local(e){const b=can.getBoundingClientRect();return [e.clientX-b.left,e.clientY-b.top]}
 function pagePos(p,v){return [(p[0]-v.x)/v.w,(p[1]-v.y)/v.h]}
 function point(p,v){return [v.x+p[0]*v.w,v.y+p[1]*v.h]}
 function corners(q){return [[q[0],q[1]],[q[2],q[1]],[q[2],q[3]],[q[0],q[3]]]}
 function display(){
    if(!s||!dialog.open)return;
    const v=view(),dpr=Math.min(2.5,devicePixelRatio||1);
    const cw=Math.round(v.W*dpr),ch=Math.round(v.H*dpr);
    if(!cw||!ch)return;
    if(can.width!==cw||can.height!==ch){can.width=cw;can.height=ch}
    ctx.setTransform(cw/v.W,0,0,ch/v.H,0,0);ctx.clearRect(0,0,v.W,v.H);
    ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality='high';
    ctx.drawImage(screen.im,v.x,v.y,v.w,v.h);
    if(detail){
       const [l,t,r,b]=detail.box;
       ctx.drawImage(detail.im,v.x+l*v.w,v.y+t*v.h,(r-l)*v.w,(b-t)*v.h);
    }
    ctx.save();
    ctx.beginPath();ctx.rect(v.x,v.y,v.w,v.h);ctx.clip();
    const P=s.pts;
    function line(a,b,color,width=1.4){
       ctx.strokeStyle=color;ctx.lineWidth=width;ctx.beginPath();
       ctx.moveTo(...point(a,v));ctx.lineTo(...point(b,v));ctx.stroke();
    }
    ctx.setLineDash([5,4]);
    if(P.length>=2)line(P[0],P[1],'#225fe3');
    if(P.length===3){
      const top=P[2][1];
      line([P[0][0],top],[P[1][0],top],'#3e6ccc');
      for(const p of P.slice(0,2))line([p[0],top],p,'#7c9fdf',1);
    }
    ctx.setLineDash([]);
    function rect(q,selected,index,area=false){
       const [x,y]=point(q,v),w=(q[2]-q[0])*v.w,h=(q[3]-q[1])*v.h;
       ctx.fillStyle=area?'#2d64df21':'#fff1d4da';ctx.fillRect(x,y,w,h);
       ctx.strokeStyle=area?'#2562cc':selected?'#a64400':'#d48621';
       ctx.lineWidth=selected?1.8:1.2;ctx.strokeRect(x,y,w,h);
       if(index<0)return;
       ctx.fillStyle=selected?'#a74b08':'#bb6811';ctx.fillRect(x+1,y+1,21,17);
       ctx.fillStyle='#fff';ctx.font='bold 11px sans-serif';ctx.textAlign='center';ctx.fillText(index+1,x+11,y+13);
       if(selected&&s.tool==='mask')for(const p of corners(q)){
         let [u,t]=point(p,v);ctx.fillStyle='white';ctx.fillRect(u-4,t-4,8,8);ctx.strokeRect(u-4,t-4,8,8);
       }
    }
    if($('seeMasks').checked)s.masks.forEach((q,j)=>rect(q,s.sel===j,j));
    if(dragging?.box)rect(dragging.box,true,-1,dragging.what==='area');
    if(s.line&&$('seeTrace').checked){
       const y=s.line.y,n=y.length-1;
       const [[l,a],[r,b]]=P;
       ctx.strokeStyle='#df1744';ctx.lineWidth=1.4;ctx.beginPath();
       for(let j=0;j<=n;j++)ctx.lineTo(v.x+(l+(r-l)*j/n)*v.w,v.y+(a+(b-a)*j/n-y[j]/s.line.height)*v.h);
       ctx.stroke();
    }
    P.forEach((p,i)=>{
       let [x,y]=point(p,v);ctx.fillStyle=s.edit===i?'#c06512':'#1e54cb';ctx.strokeStyle='white';ctx.lineWidth=1.5;
       ctx.beginPath();ctx.arc(x,y,5,0,Math.PI*2);ctx.fill();ctx.stroke();
       ctx.font='bold 12px sans-serif';ctx.textAlign='left';ctx.strokeText(i+1,x+7,y-6);ctx.fillText(i+1,x+7,y-6);
    });
    ctx.restore();
 }
 function requestDraw(){cancelAnimationFrame(frame);frame=requestAnimationFrame(display)}
 function viewChanged(){
    if(!s||!dialog.open)return;
    requestDraw();clearTimeout(renderTimer);const id=++renderId;
    $('zoomLabel').textContent=Math.round(s.zoom*100)+'%';
    $('smaller').disabled=s.zoom<=1;$('bigger').disabled=s.zoom>=16;
    const v=view(),side=Math.max(v.w,v.h);
    const dpr=cap(devicePixelRatio||1,1.5,2.5);
    if(side*dpr<=Math.max(...screen.pixels)||(!screen.pdf&&Math.max(...screen.pixels)>=Math.max(screen.width,screen.height))){
       detail=null;$('renderInfo').textContent='';return;
    }
    $('renderInfo').textContent='고해상도 로딩 중';
    renderTimer=setTimeout(async()=>{
      if(!s||id!==renderId)return;
      const z=view(),box=[cap((-20-z.x)/z.w),cap((-20-z.y)/z.h),cap((z.W+20-z.x)/z.w),cap((z.H+20-z.y)/z.h)];
      try{
        const part=await decode(await api('render',{asset:session.asset,page:session.page,box,pixels:Math.ceil((Math.max(z.W,z.H)+40)*dpr)}));
        if(!s||id!==renderId)return;
        detail=part;$('renderInfo').textContent='';requestDraw();
      }catch(err){if(id===renderId)$('renderInfo').textContent='확대 렌더링 실패 · '+err.message}
    },135);
 }
 function zoom(value,p){
    if(!s||dragging||pageBusy)return;
    let v=view();p=p||[v.W/2,v.H/2];const [x,y]=pagePos(p,v);
    const z=cap(value,1,16),k=s.zoom/z;
    s.cx=x-(p[0]-v.W/2)*k/v.w;s.cy=y-(p[1]-v.H/2)*k/v.h;s.zoom=z;
    viewChanged();
 }
 function guide(msg,warn=false){
    $('digmsg').textContent=msg;$('digmsg').classList.toggle('warning',warn);
 }
 function update(){
    if(!s)return;
    $('traceHint').textContent=s.traceMode==='baseline'?'처음 만난 선의 윗경계까지만 읽고, 그 위의 적분선은 건너뜁니다.':'가장 위에 있는 선을 읽습니다. 적분선과 글자가 있으면 가려 주세요.';
    $('inkHint').textContent=s.grayOnly?'색이 있는 피크도 제외됩니다. 빨간 추출선을 확인하세요.':'검정 피크와 유색 적분선이 닿을 때 켜세요.';
    const has=s.sel>=0&&!!s.masks[s.sel],n=s.pts.length;
    btns.forEach(el=>el.setAttribute('aria-pressed',el.dataset.tool===s.tool));
    steps.forEach((el,i)=>{el.className=i===s.edit||s.edit<0&&i===n?'next':i<n?'done':'';el.disabled=i>n});
    $('maskCount').textContent=s.masks.length;
    $('maskClear').disabled=!s.masks.length;$('maskUndo').disabled=!s.undo.length;
    $('maskDelete').disabled=!has;$('redoPts').disabled=n===0;
    $('maskList').replaceChildren();
    if(!s.masks.length)$('maskList').textContent='글자 가리기를 누르고 주석마다 사각형을 드래그하세요.';
    s.masks.forEach((q,i)=>{
       const el=document.createElement('button');el.textContent='영역 '+(i+1);el.className=s.sel===i?'selected':'';
       el.onclick=()=>{
         s.sel=i;s.cx=(q[0]+q[2])/2;s.cy=(q[1]+q[3])/2;tool('mask');viewChanged();
       };
       $('maskList').append(el);
    });
    can.style.cursor=space||s.tool==='pan'?'grab':s.tool==='area'?'zoom-in':'crosshair';
    const ready=!!s.line&&s.edit<0&&n===3&&!pageBusy;
    const ppmOk=[$('leftppm'),$('rightppm')].every(e=>e.value!==''&&Number.isFinite(+e.value)&&Math.abs(+e.value)<=10000)&&Math.abs(+s.l- +s.r)>=.0001;
    $('digOK').disabled=!ready||!ppmOk;
    if(pageBusy)guide('페이지를 불러오는 중입니다.');
    else if(s.error)guide(s.error,true);
    else if(s.pending)guide('가림 영역을 반영해 원본에서 추출하고 있습니다.');
    else if(!ppmOk)guide('왼쪽과 오른쪽에 서로 다른 ppm 값을 입력하세요.',true);
    else if(s.tool==='mask')guide('주석을 드래그해 가리세요. 사각형 안쪽은 이동, 모서리는 크기 조절입니다.');
    else if(s.tool==='area')guide('확대할 구간을 사각형으로 드래그하세요.');
    else if(s.tool==='pan')guide('드래그로 이동합니다. 기준점을 수정하려면 오른쪽에서 해당 항목을 선택하세요.');
    else guide(['① 피크 왼쪽의 평평한 스펙트럼 선을 클릭하세요.','② 오른쪽의 평평한 스펙트럼 선을 클릭하세요.','③ 가장 높은 피크보다 조금 위를 클릭하세요.','빨간 추출선을 확인하세요. 적분선이 피크에 닿으면 색상 설정이나 가림 영역을 사용하세요.'][s.edit>=0?s.edit:n]);
    $('traceInfo').textContent=s.line?s.line.points.toLocaleString()+'점 추출 · '+(s.traceMode==='baseline'?'기준선 ↑':'위쪽 ↓')+(s.grayOnly?' · 무채색':'')+' · 가림 '+s.masks.length+'개'+(s.line.limited?' · 페이지 크기에 맞게 해상도 조정':'')+(s.line.emptyMasked?' · 가린 열 중 '+s.line.emptyMasked+'곳은 선이 없어 기준선으로 처리':''):(screen.pdf?'PDF 원본에서 직접 추출 · 화면 배율과 무관':'이미지 원본 '+screen.width+' × '+screen.height+' px');
    requestDraw();
 }
 function recalc(delay=100){
    const id=++traceId;
    clearTimeout(traceTimer);s.line=null;s.error='';s.pending=s.pts.length===3;
    update();if(!s.pending)return;
    traceTimer=setTimeout(async()=>{
      if(!s||traceId!==id)return;
      try{
        const data=await api('scan-trace',{asset:session.asset,page:session.page,pts:s.pts,masks:s.masks,threshold:s.threshold,resolution:s.resolution,traceMode:s.traceMode,grayOnly:s.grayOnly});
        if(!s||traceId!==id)return;
        s.line=data;
      }catch(e){if(!s||traceId!==id)return;s.error=e.message}
      s.pending=false;update();
    },delay);
 }
 function tool(mode){
    if(!s||pageBusy)return;
    s.tool=mode;s.edit=-1;
    if(mode==='mask')$('seeMasks').checked=true;
    update();
 }
 function remember(){
    if(s.undo.length>=50)s.undo.shift();
    s.undo.push({masks:clone(s.masks),sel:s.sel});
 }
 function drop(all){
    if(!s||!s.masks.length||(!all&&s.sel<0))return;
    remember();if(all)s.masks=[];else s.masks.splice(s.sel,1);s.sel=-1;recalc();
 }
 function undoMask(){
    if(!s||!s.undo.length)return;
    Object.assign(s,s.undo.pop());$('seeMasks').checked=true;recalc();
 }
 function pick(p,v){
    if(!$('seeMasks').checked)return null;
    if(s.sel>=0){
      const q=s.masks[s.sel];
      const k=corners(q).findIndex(c=>Math.hypot((c[0]-p[0])*v.w,(c[1]-p[1])*v.h)<9);
      if(k!==-1)return {what:'resize',other:corners(q)[(k+2)%4],index:s.sel};
    }
    for(let i=s.masks.length-1;i>=0;i--){
       const [x,y,u,t]=s.masks[i];
       if(p[0]>=x&&p[0]<=u&&p[1]>=y&&p[1]<=t)return {what:'move',index:i,old:s.masks[i]};
    }
 }
 can.onpointerdown=e=>{
    if(!s||dragging||pageBusy||e.button>1)return;
    e.preventDefault();can.focus({preventScroll:true});
    const v=view(),start=local(e),p=pagePos(start,v);
    let kind=(space||e.button===1)?'pan':s.tool;
    if(kind!=='pan'&&p.some(t=>t<0||t>1))return;
    dragging={id:e.pointerId,start,p,v,cx:s.cx,cy:s.cy,what:kind};
    if(kind==='mask'){
       $('seeMasks').checked=true;
       if(!e.shiftKey)Object.assign(dragging,pick(p,v)||{});
    }
    if(kind==='pan')can.style.cursor='grabbing';
    can.setPointerCapture(e.pointerId);
 };
 can.onpointermove=e=>{
    const d=dragging;
    if(s&&!d&&!space&&s.tool==='mask'){
       const v=view(),h=pick(pagePos(local(e),v),v);
       can.style.cursor=h?.what==='resize'?'nwse-resize':h?.what==='move'?'move':'crosshair';
    }
    if(!s||!d||d.id!==e.pointerId)return;
    const z=local(e),p=pagePos(z,d.v).map(x=>cap(x));
    if(d.what==='pan'){
      s.cx=d.cx-(z[0]-d.start[0])/d.v.w;s.cy=d.cy-(z[1]-d.start[1])/d.v.h;
      viewChanged();return;
    }
    if(d.what==='mask'||d.what==='area')d.box=norm(d.p,p);
    if(d.what==='resize')d.box=norm(d.other,p);
    if(d.what==='move'){
       const [a,b,c,f]=d.old,dx=cap(p[0]-d.p[0],-a,1-c),dy=cap(p[1]-d.p[1],-b,1-f);
       d.box=[a+dx,b+dy,c+dx,f+dy].map(x=>cap(x));
    }
    requestDraw();
 };
 can.onpointerup=e=>{
    const d=dragging;if(!s||!d||d.id!==e.pointerId)return;
    can.onpointermove(e);dragging=null;
    if(can.hasPointerCapture(e.pointerId))can.releasePointerCapture(e.pointerId);
    const pos=local(e),dist=Math.hypot(pos[0]-d.start[0],pos[1]-d.start[1]);
    if(d.what==='point'&&dist<6){
       const i=s.edit>=0?s.edit:s.pts.length;
       if(i===3){guide('수정할 기준점을 오른쪽에서 선택하거나 다시 지정을 누르세요.');return}
       if(i===1&&d.p[0]<=s.pts[0][0])return guide('왼쪽 기준점보다 오른쪽을 클릭하세요.',true);
       if(i===2&&d.p[1]>=Math.min(s.pts[0][1],s.pts[1][1]))return guide('두 기준점보다 위를 클릭하세요.',true);
       s.pts[i]=d.p;s.edit=-1;recalc(0);return;
    }
    if(d.box){
       const [x,y,u,t]=d.box;
       if(d.what==='area'&&(u-x)*d.v.w>=5&&(t-y)*d.v.h>=5){
          s.cx=(x+u)/2;s.cy=(y+t)/2;
          s.zoom=cap(s.zoom*Math.min((d.v.W-30)/((u-x)*d.v.w),(d.v.H-30)/((t-y)*d.v.h)),1,16);
          s.tool=s.previousTool||'point';viewChanged();
       }else if(d.what!=='area'){
          if(d.index!=null)s.sel=d.index;
          if((u-x)*d.v.w>=3&&(t-y)*d.v.h>=3&&dist>=3){
             if(d.what==='mask'&&s.masks.length>=200){update();return guide('한 페이지에 200개까지 지정할 수 있습니다.',true)}
             remember();s.sel=d.index??s.masks.length;s.masks[s.sel]=d.box;recalc();return;
          }else if(d.index==null)s.sel=-1;
       }
    }
    update();
 };
 can.onpointercancel=()=>{dragging=null;update()};
 can.onwheel=e=>{if(!s)return;e.preventDefault();zoom(s.zoom*(e.deltaY<0?1.25:.8),local(e))};
 $('smaller').onclick=()=>zoom(s.zoom/1.4);
 $('bigger').onclick=()=>zoom(s.zoom*1.4);
 $('fitPage').onclick=()=>{if(!s)return;s.zoom=1;s.cx=s.cy=.5;viewChanged()};
 btns.forEach(el=>el.onclick=()=>{
    if(el.dataset.tool==='area'&&s.tool!=='area')s.previousTool=s.tool;
    tool(el.dataset.tool);
 });
 steps.forEach((el,i)=>el.onclick=()=>{tool('point');s.edit=i;update()});
 $('redoPts').onclick=()=>{s.pts=[];tool('point');recalc()};
 $('maskUndo').onclick=undoMask;$('maskDelete').onclick=()=>drop(false);$('maskClear').onclick=()=>drop(true);
 $('seeTrace').onchange=requestDraw;$('seeMasks').onchange=requestDraw;
 dialog.onkeydown=e=>{
    if(!s||e.target.matches('input, select'))return;
    if(e.code==='Space'&&(e.target===can||e.target===dialog||can.matches(':hover'))){space=true;e.preventDefault();can.style.cursor='grab'}
    if(dragging)return;
    if(e.ctrlKey&&e.key.toLowerCase()==='z'){e.preventDefault();undoMask()}
    if(e.key==='Delete'&&s.tool==='mask'){e.preventDefault();drop(false)}
    if(e.key==='+'||e.key==='=')zoom(s.zoom*1.4);
    if(e.key==='-')zoom(s.zoom/1.4);
 };
 window.addEventListener('keyup',e=>{if(e.code==='Space'&&space){space=false;update()}});
 window.addEventListener('blur',()=>{space=false;dragging=null;if(s)update()});
 $('shadeLevel').oninput=e=>{$('dark').value=e.target.value;s.threshold=+e.target.value;recalc(220)};
 $('dark').onchange=e=>{s.threshold=cap(Math.round(+e.target.value||155),20,250);$('shadeLevel').value=e.target.value=s.threshold;recalc()};
 $('traceMode').onchange=e=>{s.traceMode=e.target.value;recalc(0)};
 $('grayOnly').onchange=e=>{s.grayOnly=e.target.checked;recalc(0)};
 $('quality').onchange=e=>{s.resolution=+e.target.value;recalc()};
 for(const [key,name] of [['l','leftppm'],['r','rightppm']])$(name).oninput=e=>{s[key]=e.target.value;update()};
 function cancelDraw(){
    clearTimeout(renderTimer);clearTimeout(traceTimer);cancelAnimationFrame(frame);
    ++renderId;++traceId;detail=null;dragging=null;space=false;
 }
 function show(page,im){
    cancelDraw();screen=im;session.page=page;
    s=session.states[page]??=empty();pageBusy=false;
    $('page').max=im.pages;$('page').value=page;$('pages').textContent='/ '+im.pages;
    $('pagePicker').hidden=im.pages<2;$('prevPage').disabled=page===1;$('nextPage').disabled=page===im.pages;
    $('docName').textContent=session.req.name;$('scanSide').textContent=names[session.i];
    $('leftppm').value=s.l;$('rightppm').value=s.r;
    $('traceMode').value=s.traceMode;$('grayOnly').checked=s.grayOnly;
    $('dark').value=$('shadeLevel').value=s.threshold;$('quality').value=s.resolution;
    $('quality').disabled=!screen.pdf;
    if(!screen.pdf){$('quality').add(new Option('원본 이미지 해상도','0'));$('quality').value='0'}
    $('seeTrace').checked=$('seeMasks').checked=true;
    if(!dialog.open)dialog.showModal();
    can.focus({preventScroll:true});viewChanged();recalc();
 }
 async function go(pg){
    if(!s||pageBusy)return;
    if(!Number.isInteger(pg)||pg<1||pg>screen.pages||pg===session.page){$('page').value=session.page;return}
    const cur=session;
    pageBusy=true;update();dialog.querySelector('.scanbody').inert=true;
    try{
       const image=await decode(await api('render',{asset:cur.asset,page:pg}));
       if(cur===session){dialog.querySelector('.scanbody').inert=false;show(pg,image)}
    }catch(e){if(cur===session){pageBusy=false;$('page').value=session.page;dialog.querySelector('.scanbody').inert=false;update();guide(e.message,true)}}
 }
 $('page').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();go(+$('page').value)}};
 $('page').onchange=()=>go(+$('page').value);
 $('prevPage').onclick=()=>go(session.page-1);$('nextPage').onclick=()=>go(session.page+1);
 async function open(i,req,restore){
    const page=restore?.page||1;
    const result=await api('scan-open',{data:req.data,page});
    try{
       const im=await decode(result);
       session={asset:result.asset,i,req,page,states:restore?clone(restore.states):{}};
       show(page,im);
    }catch(e){api('scan-close',{asset:result.asset}).catch(()=>{});throw e}
 }
 async function reopen(i){
    const old=saved.get(files[i]);if(!old||busy)return;
    setBusy(true);
    try{await open(i,old.req,old)}catch(e){toast(e.message)}finally{setBusy(false)}
 }
 $('digOK').onclick=()=>{
    if(!s?.line||$('digOK').disabled||dragging||pageBusy)return;
    const l=+s.l,r=+s.r,y=s.line.y.slice(),x=y.map((_,i)=>l+(r-l)*i/(y.length-1));
    if(l>r){x.reverse();y.reverse()}
    const file={x,y,name:session.req.name,image:true,kind:screen.pdf?'PDF 근사 추출':'이미지 근사 추출',
      calibration:{pts:s.pts,l,r,page:session.page,threshold:s.threshold,masks:s.masks,
         traceMode:s.line.traceMode,grayOnly:s.line.grayOnly,
         normalized:true,origin:'top-left',resolution:screen.pdf?s.resolution:'native',
         columns:s.line.points,pageHeightPx:s.line.height,emptyMasked:s.line.emptyMasked}};
    for(const page of Object.values(session.states)){page.line=null;page.pending=false;page.edit=-1}
    saved.set(file,{req:session.req,page:session.page,states:session.states});
    files[session.i]=file;dialog.close();invalidate();
 };
 $('cancelScan').onclick=()=>dialog.close();
 dialog.onclose=()=>{
    cancelDraw();
    if(session)api('scan-close',{asset:session.asset}).catch(()=>{});
    session=s=screen=null;pageBusy=false;dialog.querySelector('.scanbody').inert=false;
    can.width=can.height=1;
    if($('quality').options.length>3)$('quality').remove(3);
 };
 new ResizeObserver(viewChanged).observe($('paper'));
 return {open,reopen};
})();
