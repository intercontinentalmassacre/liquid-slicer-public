const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=['plate-world','surface-normals','viewer'].map(name=>
  fs.readFileSync(require.resolve('../desktop/'+name+'.js'),'utf8')).join('\n');

function exercise(native){
  const stageHandlers={},canvasHandlers={};
  const outline={style:{},dataset:{},hidden:true};
  const contour={style:{display:'none'},children:Array.from({length:3},()=>({style:{},
    setAttribute(name,value){this[name]=value;},
  }))};
  const bounds={left:0,top:0,width:200,height:200};
  const frames=[],paths=[];
  let frame,captured,edits=0,history=0,tool='points';
  const canvas={
    id:'view',style:{},parentElement:{addEventListener(name,fn){stageHandlers[name]=fn;}},
    getBoundingClientRect:()=>bounds,getContext:()=>null,focus(){},closest:()=>null,
    addEventListener(name,fn){canvasHandlers[name]=fn;},
    setPointerCapture(id){captured=id;},hasPointerCapture:id=>id===captured,
    releasePointerCapture(){captured=null;},
  };
  const overlay={
    getContext:()=>({setTransform(){},clearRect(){},stroke(path){paths.push(path.d);}}),
  };
  const elements={
    facePickOutline:outline,facePickContour:contour,repairOverlay:overlay,settings:{hidden:false},
    ...(native && Object.fromEntries(['plate','viewCube','lowestFace'].map(name=>[name,{
      getBoundingClientRect:()=>bounds,getContext:()=>null,
    }]))),
  };
  const window={devicePixelRatio:1,addEventListener(){}};
  if(native)window.webkit={messageHandlers:{liquidInput:{postMessage(data){frames.push(JSON.parse(data));}}}};
  const sandbox={
    document:{getElementById:id=>elements[id]??null,documentElement:{dataset:{},classList:{add(){}}}},
    window,innerWidth:200,innerHeight:200,requestAnimationFrame(fn){frame=fn;return 1;},
    cancelAnimationFrame(){},matchMedia:()=>({matches:true,addEventListener(){}}),
    ResizeObserver:class{observe(){}},Path2D:class{constructor(d){this.d=d;}},
    cavityField:()=>null,controls(){},drawLiquidBed(){},screenScaleMm:()=>10,parts:[],
  };
  const meshEditor=vm.runInNewContext(source+'\nmeshEditor',sandbox);
  const viewer=meshEditor(canvas,()=>edits++,()=>history++);
  let project;
  viewer.attachTableTools(scene=>{
    project=scene.project;
    return {get name(){return tool;},placingPoints:()=>tool==='points',draw(){},manual(){},cancel(){},
      pointer(){},dragging(){return false;}};
  });
  const triangle=(x,z)=>[x-1,-1,z, x+1,-1,z, x,1,z];
  // Faces 0 and 1 share a projection, with less than the usual marker depth bias between them.
  const vertices=new Float32Array([...triangle(-3,.003),...triangle(-3,0),...triangle(3,0),...triangle(0,0)]);
  const faces=new Uint32Array(vertices.length/3).map((_,i)=>i);
  const points=[0,1,2,3].map(face=>[face,.25,.5]);
  viewer.load(vertices,faces,'mesh',[8,2,1],points);
  const mode=native?'native':'browser';
  // Use the editable points tool and a deterministic underside view.
  viewer.mode('manual');
  viewer.beginContactEdit();
  viewer.setContactBatch(true);
  viewer.hideFaces([[3,4]]);
  const paint=()=>{
    if(frame){const render=frame;frame=null;render();}
  };
  viewer.view(true);
  paint();
  const markXY=(x,z)=>project([x,0,z]).slice(0,2);
  const positions=[markXY(-3,0),markXY(3,0)];
  assert.ok(positions.every(([x,y])=>x>=0 && x<200 && y>=0 && y<200),mode);
  const pointer=([x,y],{ctrl=false,shift=false,alt=false,button=0}={})=>({target:canvas,isPrimary:true,
    pointerId:1,button,clientX:x,clientY:y,ctrlKey:ctrl,shiftKey:shift,altKey:alt,preventDefault(){}});
  const key=key=>canvasHandlers.keydown({key,preventDefault(){},stopImmediatePropagation(){}});
  function gesture(start,end,{ctrl=false,shift=false,alt=false,button=0,cancel=false}={}){
    const modifiers={ctrl,shift,alt,button};
    const moved=Math.hypot(end[0]-start[0],end[1]-start[1])>3;
    if(native){
      const contacts=button===0 && !alt && !!frames.at(-1).contactBatch;
      const packet={id:1,token:'mesh',tool,button,handle:'',ctrl,shift,alt,contacts};
      const send=(phase,[x,y])=>window.prepareSceneInput({...packet,phase,x,y,moved,
        action:contacts?'contacts':moved?button===1?'pan':'orbit':'tap'});
      send('down',start);
      send(cancel?'cancel':'up',end);
    }else{
      stageHandlers.pointerdown(pointer(start,modifiers));
      canvas.onpointermove(pointer(end,modifiers));
      if(button===0 && !alt && moved)assert.equal(outline.hidden,false);
      if(cancel){
        key('Escape');
        assert.equal(captured,null);
      }
      canvas.onpointerup(pointer(end,modifiers));
      assert.equal(outline.hidden,true);
    }
    paint();
  }
  const picked=()=>Array.from(viewer.selectedContacts);
  gesture([197,197],[3,3]);
  assert.deepEqual(picked(),[1,2],mode+' picks foreground contacts and skips hidden parts');
  if(native)assert.ok(frames.at(-1).paths.some(group=>group.color==='#8ce8ff' && (group.path.match(/M/g)||[]).length===2));
  else assert.ok(paths.some(path=>(path.match(/M/g)||[]).length===2),mode+' highlights two markers');
  gesture(positions[0],positions[0]);
  assert.deepEqual(picked(),[1],mode+' click picks just the closest visible contact');
  gesture(positions[1],positions[1],{shift:true});
  assert.deepEqual(picked(),[1,2]);
  gesture(positions[0],positions[0],{ctrl:true});
  assert.deepEqual(picked(),[2]);
  gesture([197,197],[3,3],{cancel:true});
  assert.deepEqual(picked(),[2],mode+' cancellation keeps prior selection');

  const click=(position,modifiers)=>{
    stageHandlers.pointerdown(pointer(position,modifiers));
    canvas.onpointerup(pointer(position));
  };
  const sendContour=(vertices,overrides={})=>{
    const {token,tool,contactShape,contactEpoch}=frames.at(-1);
    window.prepareSceneInput({phase:'up',action:'contacts',contacts:true,token,tool,contactShape,contactEpoch,
      points:vertices,...overrides});
  };
  function chooseShape(shape){
    assert.equal(viewer.setContactSelectionShape(shape),true);
    assert.equal(viewer.contactSelectionShape,shape);
    paint();
    if(native)assert.equal(frames.at(-1).contactShape,shape);
  }
  function drawPolygon(vertices,modifiers={},enter=false){
    if(native)sendContour(vertices,modifiers);
    else{
      click(vertices[0],modifiers);
      assert.equal(contour.style.display,'',mode+' shows first vertex');
      for(const point of vertices.slice(1))click(point,{ctrl:true});
      if(enter)key('Enter');
      else click(vertices[0]);
      assert.equal(contour.style.display,'none',mode+' hides closed polygon');
    }
    paint();
  }
  function drawLasso(vertices,modifiers={},cancel=false){
    if(native)sendContour(vertices,modifiers);
    else{
      const start=vertices[0],end=vertices.at(-1);
      stageHandlers.pointerdown(pointer(start,modifiers));
      const move=pointer(vertices.at(-2));
      move.getCoalescedEvents=()=>vertices.slice(1,-2).map(([clientX,clientY])=>({clientX,clientY}));
      canvas.onpointermove(move);
      assert.equal(contour.style.display,'',mode+' shows the drawn lasso');
      if(cancel)key('Escape');
      canvas.onpointerup(pointer(end));
      assert.equal(contour.style.display,'none',mode+' hides the lasso on release or cancellation');
    }
    paint();
  }
  const [left,right]=positions.map(position=>position[0]);
  const concave=[[5,40],[195,40],[195,72],[(left+right)/2,72],[(left+right)/2,128],[195,128],[195,165],[5,165]];
  const rightBox=[[right-10,90],[right+10,90],[right+10,110],[right-10,110]];
  const invalid=[[10,30],[20,30],[26,30]];
  assert.equal(viewer.contactSelectionShape,'box');
  chooseShape('polygon');
  assert.deepEqual(picked(),[2],mode+' switching shape preserves the prior selection');
  drawPolygon(concave);
  assert.deepEqual(picked(),[1],mode+' closes concave polygon and skips occluded, hidden and excluded contacts');
  drawPolygon(rightBox,{shift:true},true);
  assert.deepEqual(picked(),[1,2],mode+' uses modifiers from the first click and supports Enter');
  drawPolygon(invalid,{},true);
  assert.deepEqual(picked(),[1,2],mode+' ignores a collinear polygon');
  if(native){
    const {contactEpoch}=frames.at(-1);
    sendContour(rightBox,{token:'replaced'});
    sendContour(rightBox,{tool:'orbit'});
    viewer.hideFaces([]);
    sendContour(rightBox,{contactEpoch});
    viewer.hideFaces([[3,4]]);
    paint();
    assert.deepEqual(picked(),[1,2],mode+' rejects final packets from stale contexts');
  }else{
    for(const point of rightBox)click(point);
    key('Escape');
    key('Enter');
    assert.deepEqual(picked(),[1,2],mode+' Escape cancels a complete but unclosed polygon');
    for(const point of rightBox)click(point);
    tool='orbit';
    viewer.refreshView();
    paint();
    tool='points';
    key('Enter');
    assert.deepEqual(picked(),[1,2],mode+' changing tool discards an unfinished polygon');
    for(const point of rightBox)click(point);
  }
  chooseShape('lasso');
  if(!native){
    key('Enter');
    assert.equal(contour.style.display,'none');
    assert.deepEqual(picked(),[1,2],mode+' shape change discards an unfinished polygon');
    drawLasso(concave,{},true);
    assert.deepEqual(picked(),[1,2],mode+' Escape cancels an active lasso');
  }
  drawLasso(concave,{ctrl:true,shift:true});
  assert.deepEqual(picked(),[2],mode+' lasso uses Ctrl toggle in a concave region');
  drawLasso(invalid);
  assert.deepEqual(picked(),[2],mode+' ignores a collinear lasso');
  chooseShape('box');

  for(const [button,alt] of [[1,false],[2,false],[0,true]]){
    const before=Array.from(project([0,2,0]));
    gesture([20,20],[35,33],{button,alt});
    assert.notDeepEqual(Array.from(project([0,2,0])),before,mode+' camera gesture still works');
    assert.deepEqual(picked(),[2]);
  }
  viewer.setSection(0);
  paint();
  if(native)assert.equal(frames.at(-1).contactBatch,false);
  assert.deepEqual(picked(),[]);
  assert.equal(viewer.selectContacts([1,2]),false,mode+' slice blocks selection');
  assert.equal(edits,0,mode+' scene selection never edits geometry');
  assert.equal(history,0,mode+' scene selection never records project history');
}
exercise(false);
exercise(true);
