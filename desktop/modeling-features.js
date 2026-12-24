function modelingFeatureEditor(){
  const section=get('modelingFeatures');
  const startPanel=get('modelingFeatureStart'), sketchPanel=get('modelingSketchFields'), extrudePanel=get('modelingExtrudeFields');
  const start=get('modelingStartSketch'), history=get('modelingFeatureHistory'), historySection=get('modelingFeatureList');
  const faceSketchHint=get('modelingFaceSketchHint');
  const historySearch=get('modelingHistorySearch'), historyEmpty=get('modelingHistoryEmpty');
  const historyRows=new Map();
  const advance=get('modelingContinueExtrusion'), back=get('modelingSketchBack'), apply=get('modelingApplyExtrusion');
  const sketchView=get('modelingSketchView');
  const polygonFields=get('modelingPolygonFields'), vertices=get('modelingPolygonVertex');
  const contourSelect=get('modelingPolygonContour'), newContour=get('modelingPolygonNewContour');
  const removeContour=get('modelingPolygonRemoveContour');
  const maxContours=32, maxContourPoints=256, maxPolygonPoints=1024;
  const polygonU=get('modelingPolygonU'), polygonV=get('modelingPolygonV');
  const addVertex=get('modelingPolygonAdd'), moveVertex=get('modelingPolygonMove');
  const removeVertex=get('modelingPolygonRemove'), closePolygon=get('modelingPolygonClose');
  const polygonHint=get('modelingPolygonHint');
  const pathFields=get('modelingPathFields'), circleFields=get('modelingCircleFields');
  const beginLine=get('modelingPolygonLine'), beginCircle=get('modelingPolygonCircle'), beginArc=get('modelingPolygonArc');
  const beginRectangle=get('modelingPolygonRectangle'), beginSlot=get('modelingPolygonSlot');
  const compoundToolSteps={
    rectangle:['Укажите первый угол прямоугольника.','Укажите противоположный угол.'],
    slot:['Укажите центр первого закругления.','Укажите центр второго закругления.','Укажите точку на боковой стороне паза.']
  };
  const cancelCurve=get('modelingPolygonCancelCurve');
  const circleU=get('modelingCircleU'), circleV=get('modelingCircleV'), circleRadius=get('modelingCircleRadius');
  const applyCircle=get('modelingCircleApply');
  const arcFields=get('modelingPolygonArcFields'), arcSegment=get('modelingPolygonArcSegment');
  const arcSweep=get('modelingPolygonArcSweep'), applyArc=get('modelingPolygonApplyArc');
  const constraintList=get('modelingConstraintList'), constraintKind=get('modelingConstraintKind');
  const constraintValue=get('modelingConstraintValue'), constraintU=get('modelingConstraintU'), constraintV=get('modelingConstraintV');
  const applyConstraint=get('modelingConstraintApply'), removeConstraint=get('modelingConstraintRemove');
  const constraintHint=get('modelingConstraintHint'), constraintTarget=get('modelingConstraintTarget');
  const angleStart=get('modelingAngleStart'), angleForm=get('modelingAngleForm'), angleHint=get('modelingAngleHint');
  const angleValue=get('modelingAngleValue'), angleApply=get('modelingAngleApply'), angleCancel=get('modelingAngleCancel');
  const distanceStart=get('modelingDistanceStart'), distanceForm=get('modelingDistanceForm'), distanceHint=get('modelingDistanceHint');
  const distanceValue=get('modelingDistanceValue'), distanceApply=get('modelingDistanceApply'), distanceCancel=get('modelingDistanceCancel');
  const constraintNames={horizontal:'Горизонталь',vertical:'Вертикаль',distanceU:'Размер Δu',distanceV:'Размер Δv',
    fixed:'Фиксация',angle:'Угловой размер',pointDistance:'Расстояние'};
  const patternPanel=get('modelingPatternFields'), startPattern=get('modelingStartPattern');
  const startCircularPattern=get('modelingStartCircularPattern');
  const patternFromSource=get('modelingPatternFromSource'), applyPattern=get('modelingApplyPattern');
  const patternSource=get('modelingPatternSource'), patternDirection=get('modelingPatternDirection');
  const patternVector=['X','Y','Z'].map(axis=>get('modelingPattern'+axis));
  const patternOrigin=['X','Y','Z'].map(axis=>get('modelingPatternOrigin'+axis));
  const patternSpacing=get('modelingPatternSpacing'), patternAngle=get('modelingPatternAngle'), patternCount=get('modelingPatternCount');
  const patternHint=get('modelingPatternHint');
  const patternAxes={'+X':[1,0,0],'-X':[-1,0,0],'+Y':[0,1,0],'-Y':[0,-1,0],'+Z':[0,0,1],'-Z':[0,0,-1]};
  const edgePanel=get('modelingEdgeFeatureFields'), edgeSize=get('modelingEdgeFeatureSize');
  const applyEdge=get('modelingApplyEdgeFeature'), edgeHint=get('modelingEdgeFeatureHint');
  const pickEdgeSet=get('pickEdgeFeatureSet'), edgeSelection=get('modelingEdgeFeatureSelection');
  const edgeList=get('modelingEdgeFeatureSelections'), removeEdgePick=get('removeEdgeFeaturePick');
  const clearEdgePicks=get('clearEdgeFeaturePicks');
  const syncEdgeList=modelingEdgePickList(edgeList,get('modelingEdgeFeatureCount'),removeEdgePick,clearEdgePicks);
  const cancel=get('modelingCancelFeature'), remove=get('modelingRemoveFeature'), out=get('modelingSketchAxes');
  const fields={
    plane:get('modelingSketchPlane'),shape:get('modelingSketchShape'),
    width:get('modelingSketchWidth'),height:get('modelingSketchHeight'),
    u:get('modelingSketchU'),v:get('modelingSketchV'),offset:get('modelingSketchOffset'),
    depth:get('modelingExtrudeDepth'),operation:get('modelingExtrudeOperation'),
    extent:get('modelingExtrudeExtent'),reverseDepth:get('modelingExtrudeReverseDepth')
  };
  const names={new:'Новая деталь',union:'Объединить',difference:'Вычесть',intersection:'Пересечь'};
  const wrapNames={wrapEmboss:'Выступ',wrapCut:'Вырез'};
  const wrapSetup=get('modelingWrapSetup'), wrapPlane=get('modelingWrapPlane'), wrapProfile=get('modelingWrapProfile');
  const wrapContinue=get('modelingWrapContinue');
  const extentNames={blind:'На глубину',symmetric:'Симметрично',twoSided:'В обе стороны',throughAll:'Насквозь'};
  const edgeNames={chamfer:'Фаска',fillet:'Скругление'};
  const patternNames={linearPattern:'Линейный массив',circularPattern:'Круговой массив'};
  const titles={new:'Выдавливание',union:'Объединение',difference:'Вырез',intersection:'Пересечение',
    tangentPlane:'Касательная плоскость',wrapEmboss:'Обёртка · Выступ',wrapCut:'Обёртка · Вырез',...patternNames,...edgeNames};
  const featureIcons={new:'sketchAdvance',union:'sketchAdvance',difference:'cut',intersection:'sketchAdvance',
    chamfer:'cadChamfer',fillet:'cadFillet',linearPattern:'cadPattern',circularPattern:'cadCircularPattern',tangentPlane:'tangentPlane',wrapEmboss:'cadWrap',wrapCut:'cadWrap'};
  const axes={XY:'u = X, v = Y, ось выдавливания +Z.',XZ:'u = X, v = Z, ось выдавливания −Y.',
    YZ:'u = Y, v = Z, ось выдавливания +X.',face:'u и v лежат в плоскости эскиза. Ось выдавливания перпендикулярна ей.'};
  let open=false, stage=null, draft=null, sending=false, operationsKey, extentKey, plateKey, previewKey;
  let facePick=null, facePickError='', planeOptionsKey, pendingWrap=null;
  let historyOwner, historyRevision, historyGeneration=0, patternSourceKey;
  const emptyPath=()=>({kind:'path',points:[],bulges:[],closed:false});
  let polygonContours=[emptyPath()], activeContour=0, polygonSelected=null, polygonError='';
  let drawingCurve=null, pendingPoint=null, toolPicks=[], arcDraftBase=null, arcIndex=null, arcOptionsKey, faceOnSync=false;
  let linePaused=false, dimensionEdit=null, angleDraft=null, angleError='', distanceDraft=null, distanceError='';
  let displayedVertexCount, displayedContours;
  const ringChecks=new WeakMap(), contourPairChecks=new WeakMap(), ringOutlines=new WeakMap(), ringSides=new WeakMap();
  let polygonConstraints=[], constraintIndex=null, constraintError='', constraintListKey, constraintTargetKey;
  const sketchExpansion=new Map();
  let edgeRequest=0, edgeInput=null, edgeInputError='', edgePicksNeedReload=false;

  function update(node,property,value){
    if(node[property]!==value)node[property]=value;
  }
  function chosenPart(includeMesh=!!draft?.frame){
    if(selectedParts.size!==1)return null;
    const part=parts.find(part=>selectedParts.has(part.id));
    return includeMesh || part?.features?.length ? part ?? null : null;
  }
  function sourceRevision(part){
    return part ? JSON.stringify([part.id,part.instance,part.features,part.featureTip]) : null;
  }
  function sketch(){
    const {plane,shape}=fields, offset=fields.offset.valueAsNumber;
    const support=plane.value==='face' && draft?.frame ? {frame:draft.frame,
      ...(Number.isInteger(draft.planeFeature) ? {planeFeature:draft.planeFeature} : {})} : {};
    if(shape.value==='polygon'){
      const base={plane:plane.value,shape:shape.value,offset,...support,
        ...(polygonConstraints.length ? {constraints:polygonConstraints} : {})};
      if(polygonContours.some(hasCurves))return {...base,curves:polygonContours.map(curveDefinition)};
      const contours=polygonContours.map(ring=>ring.points);
      return {...base,...(contours.length===1 ? {points:contours[0]} : {contours})};
    }
    const {width,height,u,v}=Object.fromEntries(['width','height','u','v']
      .map(key=>[key,fields[key].valueAsNumber]));
    return {plane:plane.value,shape:shape.value,width,height:shape.value==='circle' ? width : height,u,v,offset,...support};
  }
  function planeLabel(data){
    return data.plane==='face' ? Number.isInteger(data.planeFeature) ? 'Касательная плоскость' : 'Плоская грань' : data.plane;
  }
  function validSketch(data){
    if(!Object.hasOwn(axes,data.plane) || !(Math.abs(data.offset)<=10000) || (data.plane==='face' && !data.frame))return false;
    if(data.shape==='polygon')return !drawingCurve && !angleDraft && !distanceDraft && polygonContours.length<=maxContours && pointCount()<=maxPolygonPoints &&
      polygonContours.every(ring=>ring.closed) && !checkClosedContours();
    return ['rectangle','circle'].includes(data.shape) &&
      [data.width,data.height].every(value=>value>0 && value<=10000) &&
      [data.u,data.v].every(value=>Math.abs(value)<=10000);
  }
  function samePoint(a,b){
    return a[0]===b[0] && a[1]===b[1];
  }
  function validPoint(point){
    return Array.isArray(point) && point.length===2 && point.every(value=>typeof value==='number' && Math.abs(value)<=10000);
  }
  function curveDefinition(ring){
    return ring.kind==='circle' ? {kind:'circle',center:ring.center,radius:ring.radius} :
      {kind:'path',points:ring.points,bulges:ring.bulges};
  }
  function hasCurves(ring){
    return ring.kind==='circle' || ring.bulges.some(bulge=>bulge!==0);
  }
  function handles(ring){
    return ring.kind==='path' ? ring.points : sketchCurveHandles(curveDefinition(ring));
  }
  function outline(ring){
    if(!hasCurves(ring))return ring.points;
    if(!ringOutlines.has(ring))ringOutlines.set(ring,sketchCurveRing(curveDefinition(ring),ring.closed));
    return ringOutlines.get(ring);
  }
  function pointCount(){
    return polygonContours.reduce((sum,ring)=>sum+handles(ring).length,0);
  }
  function profileGridStep(){
    return typeof sketchGridStep==='function' ? sketchGridStep() : window.sketchGridStep?.() ?? 0;
  }
  function polygonPreview(data){
    const preview=distanceDraft?.preview;
    const rings=preview?.rings ?? polygonContours;
    const active=rings[activeContour];
    return {...data,planeLabel:planeLabel(data),points:outline(active),closed:active.closed,selected:polygonSelected,
      contours:rings.map(outline),closedContours:rings.map(ring=>ring.closed),
      handles:rings.map(handles),curves:rings.map(curveDefinition),
      activeContour,drawingCurve,pendingPoint,toolPicks,linePaused,constraints:preview?.constraints ?? polygonConstraints,
      anglePicks:angleDraft?.refs ?? [],anglePicking:window.sketchAnglePick.active,
      distancePicks:distanceDraft?.refs ?? [],distancePicking:window.sketchDistancePick.active,gridStep:profileGridStep()};
  }
  function canClose(ring){
    return ring.kind==='circle' || ring.points.length>=3 ||
      (ring.points.length===2 && ring.bulges.some(bulge=>bulge!==0));
  }
  function checkPolygon(ring){
    if(!ringChecks.has(ring)){
      const message=!canClose(ring) ? 'Добавьте третью вершину или замкните путь дугой.' :
        outline(ring).length<3 ? 'Проверьте размер окружности или угол дуги.' : polygonProblem(outline(ring));
      ringChecks.set(ring,message);
    }
    return ringChecks.get(ring);
  }
  function turn(a,b,c){
    const x=(b[0]-a[0])*(c[1]-a[1]), y=(b[1]-a[1])*(c[0]-a[0]);
    const cross=x-y;
    return Math.abs(cross)<=8*Number.EPSILON*(Math.abs(x)+Math.abs(y)) ? 0 : Math.sign(cross);
  }
  function between(a,p,b){
    return [0,1].every(axis=>p[axis]>=Math.min(a[axis],b[axis]) && p[axis]<=Math.max(a[axis],b[axis]));
  }
  function intersects(a,b,c,d){
    const ac=turn(a,b,c), ad=turn(a,b,d), ca=turn(c,d,a), cb=turn(c,d,b);
    return (ac*ad<0 && ca*cb<0) || (!ac && between(a,c,b)) || (!ad && between(a,d,b)) ||
      (!ca && between(c,a,d)) || (!cb && between(c,b,d));
  }
  function sides(points){
    if(!ringSides.has(points)){
      const sorted=points.map((a,i)=>{
        const b=points[(i+1)%points.length];
        return {a,b,i,lowX:Math.min(a[0],b[0]),highX:Math.max(a[0],b[0]),
          lowY:Math.min(a[1],b[1]),highY:Math.max(a[1],b[1])};
      }).sort((a,b)=>a.lowX-b.lowX);
      ringSides.set(points,sorted);
    }
    return ringSides.get(points);
  }
  function sidesMeet(a,b){
    return a.lowY<=b.highY && a.highY>=b.lowY && a.lowX<=b.highX && a.highX>=b.lowX &&
      intersects(a.a,a.b,b.a,b.b);
  }
  function contoursMeet(left,right){
    let pairs=contourPairChecks.get(left);
    if(!pairs){pairs=new WeakMap();contourPairChecks.set(left,pairs);}
    if(!pairs.has(right)){
      const other=sides(right);
      let first=0, crossed=false;
      for(const side of sides(left)){
        while(first<other.length && other[first].highX<side.lowX)first++;
        for(let i=first;i<other.length && other[i].lowX<=side.highX;i++){
          if(sidesMeet(side,other[i])){crossed=true;break;}
        }
        if(crossed)break;
      }
      pairs.set(right,crossed);
    }
    return pairs.get(right);
  }
  function checkClosedContours(candidate=null,index=activeContour,rings=polygonContours){
    const closed=[];
    for(const [i,oldRing] of rings.entries()){
      const ring=candidate && i===index ? candidate : oldRing;
      if(!ring.closed)continue;
      const problem=checkPolygon(ring);
      if(problem)return rings.length===1 ? problem : 'Контур '+(i+1)+'. '+problem;
      const points=outline(ring);
      const other=closed.find(item=>contoursMeet(item.points,points));
      if(other)return 'Контуры '+(other.index+1)+' и '+(i+1)+' пересекаются или касаются.';
      closed.push({index:i,points});
    }
    return '';
  }
  function polygonProblem(points){
    if(points.length<3)return 'Для замыкания нужны хотя бы три вершины.';
    if(points.some(point=>!point.every(Number.isFinite)))return 'У контура недопустимые координаты.';
    if(new Set(points.map(point=>point.join(','))).size!==points.length)return 'Вершины не должны совпадать.';
    const n=points.length, origin=points[0];
    let area=0, magnitude=0;
    for(let i=0;i<n;i++){
      const a=points[i], b=points[(i+1)%n], c=points[(i+2)%n];
      if(turn(a,b,c)===0 && (b[0]-a[0])*(c[0]-b[0])+(b[1]-a[1])*(c[1]-b[1])<0)
        return 'Соседние стороны накладываются друг на друга.';
      const term=(a[0]-origin[0])*(b[1]-origin[1])-(a[1]-origin[1])*(b[0]-origin[0]);
      area+=term;
      magnitude+=Math.abs(term);
    }
    const sorted=sides(points);
    for(const [i,a] of sorted.entries()){
      for(let j=i+1;j<n && sorted[j].lowX<=a.highX;j++){
        const b=sorted[j], delta=Math.abs(a.i-b.i);
        if(delta!==1 && delta!==n-1 && sidesMeet(a,b))return 'Стороны контура пересекаются.';
      }
    }
    return Math.abs(area)<=8*Number.EPSILON*magnitude ? 'Контур должен иметь ненулевую площадь.' : '';
  }
  function solveContours(rings, constraints, anchor){
    if(!constraints.length)return rings;
    const result=typeof sketchSolveConstraints==='function' ?
      sketchSolveConstraints(rings.map(curveDefinition),constraints,anchor) :
      {error:'Решатель ограничений недоступен.'};
    if(result.error){constraintError=result.error;return null;}
    if(anchor){
      const curve=result.curves[anchor.contour];
      const actual=curve.kind==='circle' ? curve.center : curve.points[anchor.vertex];
      if(actual.some((value,axis)=>Math.abs(value-anchor.point[axis])>1e-7)){
        constraintError='Точку нельзя переместить в заданное положение из-за ограничений.';
        return null;
      }
    }
    const solved=result.curves.map((curve,index)=>({...curve,closed:rings[index].closed}));
    constraintError=checkClosedContours(null,activeContour,solved);
    return constraintError ? null : solved;
  }
  function applySolvedContours(rings,constraints,anchor){
    constraintError='';
    const solved=solveContours(rings,constraints,anchor);
    if(!solved)return false;
    polygonContours=solved;
    polygonConstraints=constraints;
    return true;
  }
  function remapConstraints(map){
    polygonConstraints=polygonConstraints.flatMap(item=>{
      const first=map({contour:item.contour,vertex:item.vertex},item.kind==='fixed' || item.kind==='pointDistance');
      if(!first)return [];
      if(item.kind!=='angle' && item.kind!=='pointDistance')return [{...item,...first}];
      const other=map({contour:item.otherContour,vertex:item.otherVertex},item.kind==='pointDistance');
      return other ? [{...item,...first,otherContour:other.contour,otherVertex:other.vertex}] : [];
    });
    constraintIndex=null;
  }
  function dropEdgeConstraints(vertex){
    remapConstraints((ref,fixed)=>!fixed && ref.contour===activeContour && ref.vertex===vertex ? null : ref);
  }
  function removeContourConstraints(contour){
    remapConstraints(ref=>ref.contour===contour ? null :
      ref.contour>contour ? {...ref,contour:ref.contour-1} : ref);
  }
  function removeVertexConstraints(vertex,count){
    const previous=(vertex+count-1)%count;
    remapConstraints((ref,fixed)=>{
      if(ref.contour!==activeContour)return ref;
      if(ref.vertex===vertex || (!fixed && ref.vertex===previous))return null;
      return ref.vertex>vertex ? {...ref,vertex:ref.vertex-1} : ref;
    });
  }
  function outgoingEdge(ring,vertex){
    if(ring?.kind!=='path' || !Number.isInteger(vertex) || vertex<0 || vertex>=ring.points.length || ring.bulges[vertex] || (vertex===ring.points.length-1 && !ring.closed))
      return null;
    return ring.points[(vertex+1)%ring.points.length] ?? null;
  }
  function constraintSelection(){
    const ring=polygonContours[activeContour], vertex=polygonSelected;
    const point=vertex===null ? null : handles(ring)[vertex];
    return {ring,vertex,point,ends:point ? outgoingEdge(ring,vertex) : null};
  }
  function fillConstraintInputs(){
    const selected=polygonConstraints[constraintIndex];
    const {point,ends}=constraintSelection();
    const kind=selected?.kind ?? constraintKind.value;
    if(selected && kind!=='angle' && kind!=='pointDistance')constraintKind.value=kind;
    const fixed=selected?.kind==='fixed' ? selected.value : point;
    constraintU.value=fixed ? String(fieldNumber(fixed[0])) : '';
    constraintV.value=fixed ? String(fieldNumber(fixed[1])) : '';
    const axis=kind==='distanceV' ? 1 : 0;
    const delta=selected && Number.isFinite(selected.value) ? selected.value : ends && point ? ends[axis]-point[axis] : null;
    constraintValue.value=delta===null ? '' : String(fieldNumber(delta));
  }
  function syncConstraintControls(locked){
    const {ring,vertex,point,ends}=constraintSelection();
    const key=JSON.stringify(polygonConstraints);
    if(key!==constraintListKey){
      constraintListKey=key;
      constraintList.replaceChildren(new Option('Новая связь',''),...polygonConstraints.map((c,index)=>
        new Option(c.kind==='pointDistance' ? 'Расстояние '+fieldNumber(c.value)+' мм · '+angleRef(c)+' / '+angleRef({contour:c.otherContour,vertex:c.otherVertex}) : c.kind==='angle' ? 'Угол '+fieldNumber(c.value)+'° · '+angleRef(c)+' / '+
          angleRef({contour:c.otherContour,vertex:c.otherVertex}) :
          constraintNames[c.kind]+' · '+angleRef(c),String(index))));
    }
    const selected=constraintIndex!==null && !!polygonConstraints[constraintIndex];
    const editingPair=['angle','pointDistance'].includes(polygonConstraints[constraintIndex]?.kind);
    update(get('modelingConstraintType'),'hidden',editingPair);
    update(constraintTarget,'hidden',editingPair);
    update(applyConstraint,'hidden',editingPair);
    update(constraintList,'value',selected ? String(constraintIndex) : '');
    update(constraintList,'disabled',locked || !polygonConstraints.length);
    update(constraintKind,'disabled',locked || !point);
    if(JSON.stringify([activeContour,vertex,constraintIndex,constraintKind.value])!==constraintTargetKey){
      fillConstraintInputs();
      constraintTargetKey=JSON.stringify([activeContour,vertex,constraintIndex,constraintKind.value]);
    }
    const kind=constraintKind.value, fixed=kind==='fixed', distance=kind==='distanceU' || kind==='distanceV';
    const target=point && (fixed ? ring.kind!=='circle' || vertex===0 : !!ends);
    const finite=distance ? Math.abs(constraintValue.valueAsNumber)<=20000 :
      !fixed || validPoint([constraintU.valueAsNumber,constraintV.valueAsNumber]);
    update(get('modelingConstraintPoint'),'hidden',!fixed || editingPair);
    update(get('modelingConstraintDistance'),'hidden',!distance || editingPair);
    update(get('modelingConstraintAxis'),'textContent',kind==='distanceV' ? 'Δv, мм' : 'Δu, мм');
    for(const input of [constraintU,constraintV,constraintValue])update(input,'disabled',locked || !target);
    update(applyConstraint,'textContent',selected ? 'Обновить связь' : 'Добавить связь');
    update(applyConstraint,'disabled',locked || editingPair || !target || !finite || !Object.hasOwn(constraintNames,kind) || (!selected && polygonConstraints.length>=4*maxPolygonPoints));
    update(removeConstraint,'hidden',!selected);
    update(removeConstraint,'disabled',locked || !selected);
    const location=point ? 'Контур '+(activeContour+1)+' · '+(ring.kind==='circle' ? (vertex===0 ? 'центр окружности' : 'радиус окружности') : 'вершина '+(vertex+1)) :
      'Выберите вершину, чтобы задать связь.';
    const side=ends && !fixed ? ' · сторона '+(vertex+1)+' → '+((vertex+1)%ring.points.length+1) : '';
    update(constraintTarget,'textContent',location+side);
    const message=constraintError || (point && !target ? (fixed ?
      'Для фиксации окружности выберите её центр.' : 'Выберите начало существующей прямой стороны.') : '');
    update(constraintHint,'textContent',message);
    update(constraintHint,'hidden',!message);
  }
  function setPolygonSelection(index){
    if(index!==polygonSelected)constraintIndex=null;
    polygonSelected=index;
    const ring=polygonContours[activeContour];
    if(index!==null && ring.kind==='path'){
      const point=ring.points[index];
      polygonU.value=String(fieldNumber(point[0]));
      polygonV.value=String(fieldNumber(point[1]));
      if(ring.bulges[index] && (ring.closed || index<ring.points.length-1))setArcSegment(index);
    }
  }
  function selectContour(index){
    activeContour=index;
    polygonU.value=polygonV.value='';
    arcIndex=null;
    setPolygonSelection(null);
    const ring=polygonContours[index];
    if(ring.kind==='circle')setCircleFields(ring);
  }
  function replaceContour(ring){
    polygonContours=polygonContours.map((other,index)=>index===activeContour ? ring : other);
  }
  function refreshPolygon(){
    sync(open);
    window.syncSceneTools?.();
  }
  function finishDrawing(){
    drawingCurve=null;
    pendingPoint=null;
    toolPicks=[];
    arcDraftBase=null;
  }
  function abortDrawing(){
    const saved=arcDraftBase;
    finishDrawing();
    if(saved && polygonContours!==saved.contours){
      polygonContours=saved.contours;
      selectContour(saved.active);
      setPolygonSelection(saved.selected);
    }
  }
  function setCircleFields({center,radius}){
    circleU.value=String(fieldNumber(center[0]));
    circleV.value=String(fieldNumber(center[1]));
    circleRadius.value=Number.isFinite(radius) ? String(fieldNumber(radius)) : '';
  }
  function canAddCircle(ring){
    return pointCount()+2<=maxPolygonPoints &&
      ((ring.kind==='path' && !ring.points.length) || polygonContours.length<maxContours);
  }
  function circleValue(){
    return {kind:'circle',center:[circleU.valueAsNumber,circleV.valueAsNumber],
      radius:circleRadius.valueAsNumber,closed:true};
  }
  function validCircle(circle){
    return validPoint(circle.center) && circle.radius>0 && circle.radius<=10000;
  }
  function saveCircle(circle,adding){
    if(!validCircle(circle)){
      polygonError='Укажите центр и положительный радиус окружности.';
      return false;
    }
    const ring=polygonContours[activeContour];
    if(adding && !canAddCircle(ring))return false;
    const problem=checkPolygon(circle);
    if(problem){polygonError=problem;return false;}
    if(adding && (ring.kind!=='path' || ring.points.length)){
      polygonContours=[...polygonContours,circle];
      selectContour(polygonContours.length-1);
    }else if(!adding && polygonConstraints.length){
      const rings=polygonContours.map((other,index)=>index===activeContour ? circle : other);
      const anchor={contour:activeContour,vertex:0,point:circle.center};
      if(!applySolvedContours(rings,polygonConstraints,anchor))return false;
      setCircleFields(polygonContours[activeContour]);
    }else{
      replaceContour(circle);
      setCircleFields(circle);
    }
    finishDrawing();
    setPolygonSelection(null);
    return true;
  }
  function isEmptyPath(ring){
    return ring.kind==='path' && !ring.points.length;
  }
  function canAddCompound(ring,tool){
    return pointCount()+4<=maxPolygonPoints && (isEmptyPath(ring) || polygonContours.length<maxContours) &&
      (tool!=='rectangle' || polygonConstraints.length+4<=4*maxPolygonPoints);
  }
  function appendCompound(point,ring){
    const steps=compoundToolSteps[drawingCurve];
    if(toolPicks.length<steps.length-1){
      if(toolPicks.length===1 && samePoint(point,toolPicks[0])){
        polygonError='Центры закруглений должны находиться в разных точках.';
        return;
      }
      toolPicks=[...toolPicks,point];
      polygonU.value=polygonV.value='';
      return;
    }
    const candidate=sketchToolContour(drawingCurve,toolPicks,point);
    if(!candidate){
      polygonError=drawingCurve==='rectangle' ? 'Укажите угол с ненулевой шириной и высотой прямоугольника.' :
        'Укажите ненулевую ширину паза в пределах эскиза.';
      return;
    }
    if(!candidate.points.every(validPoint)){
      polygonError='Контур выходит за пределы координат от −10 000 до 10 000 мм.';
      return;
    }
    if(!canAddCompound(ring,drawingCurve)){
      polygonError='Достигнут предел числа контуров, вершин или ограничений эскиза.';
      return;
    }
    const index=isEmptyPath(ring) ? activeContour : polygonContours.length;
    const rings=isEmptyPath(ring) ?
      polygonContours.map((other,i)=>i===index ? candidate : other) : [...polygonContours,candidate];
    polygonError=checkClosedContours(null,index,rings);
    if(polygonError)return;
    polygonContours=rings;
    if(drawingCurve==='rectangle'){
      const constraints=candidate.points.map((point,vertex)=>({
        kind:point[1]===candidate.points[(vertex+1)%candidate.points.length][1] ? 'horizontal' : 'vertical',
        contour:index,vertex
      }));
      polygonConstraints=[...polygonConstraints,...constraints];
    }
    finishDrawing();
    selectContour(index);
  }
  function appendCurve(point,ring){
    if(!validPoint(point)){
      polygonError='Введите конечные координаты от −10 000 до 10 000 мм.';
      return;
    }
    if(Object.hasOwn(compoundToolSteps,drawingCurve)){
      appendCompound(point,ring);
      return;
    }
    if(drawingCurve==='arc' && !ring.points.length){
      if(pointCount()>=maxPolygonPoints){
        polygonError='Достигнут предел вершин эскиза.';
        return;
      }
      replaceContour({...ring,points:[point],bulges:[0]});
      setPolygonSelection(0);
      polygonU.value=polygonV.value='';
      return;
    }
    if(!pendingPoint){
      if(drawingCurve==='arc' && samePoint(point,ring.points.at(-1))){
        polygonError='Средняя точка дуги должна отличаться от начала.';
        return;
      }
      pendingPoint=point;
      if(drawingCurve==='circle')setCircleFields({center:point});
      else polygonU.value=polygonV.value='';
      return;
    }
    if(drawingCurve==='circle'){
      saveCircle({kind:'circle',center:pendingPoint,radius:Math.hypot(point[0]-pendingPoint[0],point[1]-pendingPoint[1]),closed:true},true);
      return;
    }
    const {points,bulges}=ring;
    const closing=points.length>=2 && samePoint(point,points[0]);
    if(!closing && (points.length>=maxContourPoints || pointCount()>=maxPolygonPoints)){
      polygonError='Достигнут предел вершин. Можно замкнуть дугу на первой вершине.';
      return;
    }
    if(!closing && points.some(other=>samePoint(point,other))){
      polygonError='Конец дуги должен быть новой вершиной или первой точкой контура.';
      return;
    }
    const bulge=sketchArcBulge(points.at(-1),pendingPoint,point);
    if(!Number.isFinite(bulge) || !bulge){
      polygonError='Три точки дуги должны быть различны и не лежать на одной прямой.';
      return;
    }
    const path={...ring,closed:closing,points:closing ? points : [...points,point],
      bulges:[...bulges.slice(0,-1),bulge,...(closing ? [] : [0])]};
    polygonError=closing ? checkClosedContours(path) : outline(path).length ? '' : 'Дуга слишком велика для этого эскиза.';
    if(polygonError)return;
    replaceContour(path);
    dropEdgeConstraints(points.length-1);
    finishDrawing();
    setArcSegment(points.length-1);
    setPolygonSelection(closing ? 0 : points.length);
  }
  function moveCircleHandle(ring,index,point){
    const circle=index===0 ? {...ring,center:point} :
      {...ring,radius:Math.hypot(point[0]-ring.center[0],point[1]-ring.center[1])};
    if(!validCircle(circle)){
      polygonError='Радиус окружности должен быть положительным.';
      return;
    }
    polygonError=checkPolygon(circle);
    if(polygonError)return;
    const rings=polygonContours.map((other,i)=>i===activeContour ? circle : other);
    const anchor=index===0 ? {contour:activeContour,vertex:0,point} : undefined;
    if(applySolvedContours(rings,polygonConstraints,anchor)){
      setCircleFields(polygonContours[activeContour]);
      setPolygonSelection(index);
    }
  }
  function polygonAction({type,index=null,point,contour=activeContour,explicit=false}){
    if(locked() || stage!=='sketch' || fields.shape.value!=='polygon' ||
       !Number.isInteger(contour) || contour<0 || contour>=polygonContours.length)return false;
    const ring=polygonContours[contour], control=handles(ring);
    const exists=Number.isInteger(index) && index>=0 && index<control.length;
    if((type==='move' || type==='remove' || (type==='select' && index!==null)) && !exists)return false;
    if(validPoint(point))point=point.map(fieldNumber);
    if(type==='append' && !drawingCurve && (ring.closed || (linePaused && !explicit)))return false;
    polygonError='';
    constraintError='';
    if(activeContour!==contour && !(drawingCurve && type==='append')){
      constraintIndex=null;
      abortDrawing();
      selectContour(contour);
    }
    if(drawingCurve && type==='append'){
      appendCurve(point,polygonContours[activeContour]);
    }else if(type==='select'){
      setPolygonSelection(index);
    }else if(type==='newContour'){
      if(!control.length || polygonContours.length>=maxContours || pointCount()>=maxPolygonPoints)return false;
      finishDrawing();
      polygonContours=[...polygonContours,emptyPath()];
      linePaused=false;
      selectContour(polygonContours.length-1);
    }else if(type==='removeContour'){
      finishDrawing();
      removeContourConstraints(activeContour);
      polygonContours=polygonContours.filter((_,i)=>i!==activeContour);
      if(!polygonContours.length)polygonContours=[emptyPath()];
      selectContour(Math.min(activeContour,polygonContours.length-1));
    }else if(ring.kind==='circle'){
      if(type!=='move' || !validPoint(point) || drawingCurve)return false;
      moveCircleHandle(ring,index,point);
    }else if(type==='close'){
      const closed={...ring,closed:true};
      polygonError=checkClosedContours(closed);
      if(!polygonError)replaceContour(closed);
    }else if(type==='open'){
      if(ring.closed)dropEdgeConstraints(control.length-1);
      replaceContour({...ring,closed:false});
    }else if(type==='remove' && !drawingCurve){
      const points=control.filter((_,i)=>i!==index);
      const bulges=ring.bulges.filter((_,i)=>i!==index);
      if(points.length)bulges[(index+points.length-1)%points.length]=0;
      const next={...ring,points,bulges};
      removeVertexConstraints(index,control.length);
      const closed=ring.closed && canClose(next);
      if(ring.closed && !closed)dropEdgeConstraints(points.length-1);
      replaceContour({...next,closed});
      arcIndex=null;
      setPolygonSelection(points.length ? Math.min(index,points.length-1) : null);
    }else if(type==='append' || (type==='move' && !drawingCurve)){
      if(!validPoint(point))polygonError='Введите конечные координаты от −10 000 до 10 000 мм.';
      else if(type==='append' && control.length>=maxContourPoints)polygonError='В контуре может быть не более 256 вершин.';
      else if(type==='append' && pointCount()>=maxPolygonPoints)polygonError='В эскизе может быть не более 1024 вершин.';
      else if(control.some((other,i)=>(type==='append' || i!==index) && samePoint(point,other)))
        polygonError='Вершины не должны совпадать.';
      else if(type==='append'){
        replaceContour({...ring,points:[...control,point],bulges:control.length ? [...ring.bulges.slice(0,-1),0,0] : [0]});
        setPolygonSelection(control.length);
      }else{
        const row={...ring,points:control.map((other,i)=>i===index ? point : other)};
        const rings=polygonContours.map((other,i)=>i===activeContour ? row : other);
        if(applySolvedContours(rings,polygonConstraints,{contour:activeContour,vertex:index,point}))
          setPolygonSelection(index);
      }
    }else return false;
    refreshPolygon();
    return !polygonError && !constraintError;
  }
  function numericVertex(){
    return [polygonU.valueAsNumber,polygonV.valueAsNumber];
  }
  function setArcSegment(index){
    arcIndex=index;
    const ring=polygonContours[activeContour];
    const bulge=ring.kind==='path' ? ring.bulges[index] : undefined;
    arcSweep.value=Number.isFinite(bulge) ? String(fieldNumber(Math.atan(bulge)*720/Math.PI)) : '';
  }
  function syncArcControls(ring,locked){
    const arcs=ring.kind==='path' ? ring.bulges.flatMap((bulge,index)=>
      bulge && (ring.closed || index<ring.points.length-1) ? [index] : []) : [];
    const key=arcs.join(',');
    if(key!==arcOptionsKey){
      arcOptionsKey=key;
      arcSegment.replaceChildren(...arcs.map(index=>new Option(
        (index+1)+' → '+((index+1)%ring.points.length+1),String(index))));
    }
    if(!arcs.includes(arcIndex))setArcSegment(arcs[0] ?? null);
    update(arcFields,'hidden',!arcs.length || !!drawingCurve);
    update(arcSegment,'value',arcIndex===null ? '' : String(arcIndex));
    update(arcSegment,'disabled',locked || arcs.length<2);
    update(arcSweep,'disabled',locked || !arcs.length);
    const degrees=arcSweep.valueAsNumber, requested=Math.tan(degrees*Math.PI/720);
    update(applyArc,'disabled',locked || arcIndex===null || !(Math.abs(degrees)<360) ||
      Math.abs(requested-ring.bulges[arcIndex])<=1e-10);
  }
  function syncCurveControls(ring,locked,canAddPath){
    update(beginLine,'disabled',locked || (ring.closed && !canAddPath && !drawingCurve));
    update(beginCircle,'disabled',locked || !canAddCircle(ring));
    update(beginArc,'disabled',locked || (ring.closed && !canAddPath));
    update(beginRectangle,'disabled',locked || !canAddCompound(ring,'rectangle'));
    update(beginSlot,'disabled',locked || !canAddCompound(ring,'slot'));
    update(cancelCurve,'hidden',!drawingCurve);
    update(cancelCurve,'disabled',locked);
    const showCircle=drawingCurve==='circle' || (!drawingCurve && ring.kind==='circle');
    update(circleFields,'hidden',!showCircle);
    update(pathFields,'hidden',showCircle);
    for(const input of [circleU,circleV,circleRadius])update(input,'disabled',locked || !showCircle);
    const circle=circleValue();
    const adding=drawingCurve==='circle';
    const changed=adding || ring.kind==='circle' && (!samePoint(circle.center,ring.center) || circle.radius!==ring.radius);
    update(applyCircle,'textContent',adding ? 'Добавить окружность' : 'Изменить окружность');
    update(applyCircle,'disabled',locked || !showCircle || !validCircle(circle) || !changed ||
      (adding && !canAddCircle(ring)));
    syncArcControls(ring,locked);
  }
  function syncPolygonControls(visible,blocked){
    update(polygonFields,'hidden',!visible);
    if(!visible)return;
    const locked=blocked || stage!=='sketch', hasSelection=polygonSelected!==null;
    const ring=polygonContours[activeContour], points=handles(ring), {closed}=ring;
    const contourCount=polygonContours.length, total=pointCount();
    const canAddPath=!!points.length && contourCount<maxContours && total<maxPolygonPoints;
    const contourKey=polygonContours.map(ring=>ring.kind==='circle' ? 'c' : Number(ring.closed)).join('');
    if(displayedContours!==contourKey){
      displayedContours=contourKey;
      contourSelect.replaceChildren(...polygonContours.map((ring,index)=>
        new Option(String(index+1)+(ring.kind==='circle' ? ' · окружность' : ring.closed ? '' : ' · открыт'),String(index))));
    }
    update(contourSelect,'value',String(activeContour));
    update(contourSelect,'disabled',locked || contourCount===1);
    update(get('modelingPolygonContourField'),'hidden',contourCount===1);
    update(newContour,'disabled',locked || !canAddPath);
    update(removeContour,'disabled',locked || (contourCount===1 && !points.length));
    if(displayedVertexCount!==points.length){
      displayedVertexCount=points.length;
      const options=points.map((_,index)=>new Option(String(index+1),String(index)));
      vertices.replaceChildren(new Option('Выберите вершину',''),...options);
    }
    update(vertices,'value',hasSelection ? String(polygonSelected) : '');
    update(vertices,'disabled',locked || !!drawingCurve || !points.length);
    update(polygonU,'disabled',locked);
    update(polygonV,'disabled',locked);
    const valid=validPoint(numericVertex()), drawingArc=drawingCurve==='arc';
    const drawingCompound=Object.hasOwn(compoundToolSteps,drawingCurve), picking=drawingArc || drawingCompound;
    update(get('modelingPolygonVertexField'),'hidden',picking || !points.length);
    update(get('modelingPolygonBoundaryActions'),'hidden',picking);
    update(moveVertex,'hidden',picking || !hasSelection);
    update(removeVertex,'hidden',!hasSelection);
    update(addVertex,'textContent',picking ? 'Задать точку' : 'Добавить');
    update(addVertex,'disabled',locked || (closed && !drawingCompound) || !valid ||
      (!picking && (points.length>=maxContourPoints || total>=maxPolygonPoints)));
    update(moveVertex,'disabled',locked || !!drawingCurve || !hasSelection || !valid || samePoint(numericVertex(),points[polygonSelected]));
    update(removeVertex,'disabled',locked || !!drawingCurve || !hasSelection);
    update(closePolygon,'disabled',locked || !!drawingCurve || (!closed && !canClose(ring)));
    update(closePolygon,'textContent',closed ? 'Открыть контур' : 'Замкнуть контур');
    syncCurveControls(ring,locked,canAddPath);
    update(get('modelingConstraints'),'hidden',!!drawingCurve);
    syncConstraintControls(locked || !!drawingCurve);
    const count='Вершин: '+points.length+(contourCount>1 ? ' · всего '+total : '')+'.';
    const action=drawingCompound ? compoundToolSteps[drawingCurve][toolPicks.length] :
      drawingCurve==='circle' ? (pendingPoint ? 'Укажите точку на окружности или введите радиус.' :
      'Укажите центр на эскизе или введите координаты и радиус.') :
      drawingArc ? (pendingPoint ? 'Укажите конец дуги. Первая вершина замкнёт контур.' :
        points.length ? 'Укажите промежуточную точку дуги.' : 'Укажите начало дуги.') : '';
    const hint=polygonError || constraintError || action || checkClosedContours() ||
      (linePaused && !closed ? 'Ввод остановлен. Нажмите L, чтобы продолжить.' : '') ||
      (ring.kind==='circle' ? 'Окружность замкнута.' :
        closed ? count+(polygonContours.every(ring=>ring.closed) ? ' Контур замкнут.' : ' Замкните открытые контуры.') :
          count+' Добавьте вершины или замкните контур через первую точку.');
    update(polygonHint,'textContent',hint);
  }
  function angleRef({contour,vertex}){
    return (contour+1)+'.'+(vertex+1);
  }
  function sameAngleRef(a,b){
    return a.contour===b.contour && a.vertex===b.vertex;
  }
  function cancelAngle(restore=true){
    if(!angleDraft)return false;
    const session=angleDraft;
    angleDraft=null;
    if(restore && session.original && session.draft===draft && fields.shape.value==='polygon' &&
       session.rings===polygonContours && session.constraints===polygonConstraints){
      const original=session.original;
      fields.shape.value='rectangle';
      polygonContours=original.rings;
      polygonConstraints=original.constraints;
      activeContour=original.active;
      polygonSelected=original.selected;
      linePaused=original.linePaused;
      polygonError=original.polygonError;
      constraintError=original.constraintError;
      arcIndex=original.arcIndex;
      constraintTargetKey=null;
    }
    angleError='';
    if(polygonConstraints[constraintIndex]?.kind==='angle')constraintIndex=null;
    return true;
  }
  function angleContext(){
    return !locked() && stage==='sketch' && fields.shape.value==='polygon' && !drawingCurve &&
      (draft.index===null || draft.source===sourceRevision(chosenPart())) &&
      angleDraft.draft===draft && angleDraft.token===viewer.token && angleDraft.plane===fields.plane.value &&
      angleDraft.rings===polygonContours && angleDraft.constraints===polygonConstraints;
  }
  const validAngle=value=>Number.isFinite(value) && value>0 && value<180;
  function showAngle(refs,index,original=null){
    angleDraft={refs,index,original,draft,token:viewer.token,plane:fields.plane.value,
      rings:polygonContours,constraints:polygonConstraints};
    angleError='';
    angleValue.value=index===null ? '' : String(fieldNumber(polygonConstraints[index].value));
    refreshPolygon();
  }
  function rectanglePoints({u,v,width,height}){
    return [[-1,-1],[1,-1],[1,1],[-1,1]].map(([x,y])=>[u+x*width/2,v+y*height/2].map(fieldNumber));
  }
  function syncAngleControls(blocked){
    const available=!blocked && stage==='sketch' && !dimensionEdit && !drawingCurve && !distanceDraft;
    const rectangle=fields.shape.value==='rectangle';
    const polygon=fields.shape.value==='polygon';
    const count=angleDraft?.refs.length ?? 0;
    const sides=polygon ? polygonContours.reduce((sum,ring)=>sum+
      (ring.kind==='path' ? ring.points.filter((_,vertex)=>outgoingEdge(ring,vertex)).length : 0),0) : 0;
    const editable=draft?.index===null || draft?.source===sourceRevision(chosenPart());
    const profile=rectangle ? sketch() : null;
    const canPick=profile ? validSketch(profile) && rectanglePoints(profile).every(validPoint) : sides>=2;
    update(angleStart,'disabled',!available || !editable || !canPick);
    update(angleForm,'hidden',!available || !angleDraft);
    update(get('modelingAngleValueRow'),'hidden',count!==2);
    update(angleApply,'hidden',count!==2);
    update(angleValue,'disabled',!available || count!==2);
    update(angleApply,'disabled',!available || count!==2 || !validAngle(angleValue.valueAsNumber));
    const status=!angleDraft ? '' : count===0 ? 'Выберите первую прямую сторону.' :
      count===1 ? 'Сторона '+angleRef(angleDraft.refs[0])+' выбрана. Выберите вторую.' :
      'Стороны '+angleDraft.refs.map(angleRef).join(' и ')+'.'+
        (angleDraft.parallel ? ' Стороны параллельны. Введите угол между 0° и 180°.' : '');
    update(angleHint,'textContent',angleError || status);
  }
  window.sketchAnglePick={
    get open(){return !!angleDraft && angleContext();},
    get ready(){return this.open && angleDraft.refs.length===2 && !angleApply.disabled;},
    get active(){return !!angleDraft && angleDraft.refs.length<2 && angleContext();},
    pick(ref){
      if(!this.active)return false;
      const first=angleDraft.refs[0];
      if(!ref || !Number.isInteger(ref.contour) || !outgoingEdge(polygonContours[ref.contour],ref.vertex)){
        angleError='Щёлкните рядом с прямой стороной.';
      }else if(first && sameAngleRef(first,ref)){
        angleError='Выберите другую прямую сторону.';
      }else{
        const picked={contour:ref.contour,vertex:ref.vertex};
        if(!first)angleDraft.refs=[picked];
        else{
          const measured=sketchAngleGeometry(polygonContours.map(curveDefinition),first,picked);
          if(!measured){
            angleError='Выберите другую прямую сторону.';
            refreshPolygon();
            return true;
          }
          angleDraft.refs=[first,picked];
          angleDraft.side=measured.side;
          const degrees=fieldNumber(measured.value);
          angleDraft.parallel=!validAngle(degrees);
          angleValue.value=angleDraft.parallel ? '' : String(degrees);
        }
        angleError='';
      }
      refreshPolygon();
      if(angleDraft?.refs.length===2){
        if(window.focusModelingField)window.focusModelingField('modelingAngleValue');
        else angleValue.focus();
        angleValue.select?.();
      }
      return true;
    },
    cancel(){
      if(!cancelAngle())return false;
      refreshPolygon();
      return true;
    }
  };
  angleStart.onclick=()=>{
    if(angleStart.disabled)return;
    cancelAngle();
    const original=fields.shape.value==='rectangle' ?
      {rings:polygonContours,constraints:polygonConstraints,active:activeContour,selected:polygonSelected,
        linePaused,polygonError,constraintError,arcIndex} : null;
    if(original && !window.convertSketchToPolygon())return;
    constraintIndex=null;
    showAngle([],null,original);
  };
  angleCancel.onclick=()=>window.sketchAnglePick.cancel();
  angleValue.oninput=()=>{angleError='';refreshPolygon();};
  angleValue.onkeydown=event=>{
    if(event.key==='Enter' || event.key==='Escape'){
      event.preventDefault();
      event.stopPropagation();
      if(event.key==='Escape')window.sketchAnglePick.cancel();
      else if(!angleApply.disabled)angleApply.onclick();
    }
  };
  angleApply.onclick=()=>{
    if(angleApply.disabled || !angleDraft || !angleContext())return;
    const {refs:[first,second],index}=angleDraft;
    const next=polygonConstraints.slice();
    const duplicate=next.some((item,i)=>i!==index && item.kind==='angle' && (
      sameAngleRef(item,first) && sameAngleRef({contour:item.otherContour,vertex:item.otherVertex},second) ||
      sameAngleRef(item,second) && sameAngleRef({contour:item.otherContour,vertex:item.otherVertex},first)));
    if(duplicate){angleError='Для этой пары сторон уже задан угловой размер.';refreshPolygon();return;}
    const constraint={kind:'angle',...first,otherContour:second.contour,otherVertex:second.vertex,
      side:index===null ? angleDraft.side : next[index].side,value:angleValue.valueAsNumber};
    next[index ?? next.length]=constraint;
    if(applySolvedContours(polygonContours,next)){
      cancelAngle(false);
      refreshDimensionFields();
    }else{
      angleError=constraintError;
      constraintError='';
    }
    refreshPolygon();
  };

  function distancePoint(ref){
    const ring=polygonContours[ref?.contour];
    if(!ring || !Number.isInteger(ref.vertex) || ref.vertex<0)return null;
    if(ring.kind==='circle')return ref.vertex===0 ? ring.center : null;
    return ring.points[ref.vertex] ?? null;
  }
  function cancelDistance(restore=true){
    if(!distanceDraft)return false;
    const session=distanceDraft;
    distanceDraft=null;
    if(restore && session.original && session.draft===draft && fields.shape.value==='polygon' &&
       session.rings===polygonContours && session.constraints===polygonConstraints){
      const original=session.original;
      fields.shape.value=original.shape;
      polygonContours=original.rings; polygonConstraints=original.constraints;
      activeContour=original.active; polygonSelected=original.selected; linePaused=original.linePaused;
      polygonError=original.polygonError; constraintError=original.constraintError; arcIndex=original.arcIndex;
      constraintTargetKey=null;
    }
    distanceError='';
    if(polygonConstraints[constraintIndex]?.kind==='pointDistance')constraintIndex=null;
    return true;
  }
  function distanceContext(){
    return !locked() && stage==='sketch' && fields.shape.value==='polygon' && !drawingCurve &&
      (draft.index===null || draft.source===sourceRevision(chosenPart())) &&
      distanceDraft.draft===draft && distanceDraft.token===viewer.token && distanceDraft.plane===fields.plane.value &&
      distanceDraft.rings===polygonContours && distanceDraft.constraints===polygonConstraints;
  }
  const validDistance=value=>Number.isFinite(value) && value>0 && value<=Math.hypot(20000,20000);
  function showDistance(refs,index,original=null){
    distanceDraft={refs,index,original,draft,token:viewer.token,plane:fields.plane.value,
      rings:polygonContours,constraints:polygonConstraints};
    distanceError='';
    distanceValue.value=index===null ? '' : String(polygonConstraints[index].value);
    if(refs.length===2)previewDistance();
    refreshPolygon();
  }
  function syncDistanceControls(blocked){
    const available=!blocked && stage==='sketch' && !dimensionEdit && !drawingCurve && !angleDraft;
    const profile=fields.shape.value==='polygon' ? null : sketch();
    const count=distanceDraft?.refs.length ?? 0;
    const points=polygonContours.reduce((sum,ring)=>sum+(ring.kind==='circle' ? 1 : ring.points.length),0);
    const editable=draft?.index===null || draft?.source===sourceRevision(chosenPart());
    const canPick=profile ? profile.shape==='rectangle' && validSketch(profile) && rectanglePoints(profile).every(validPoint) : points>=2;
    update(distanceStart,'disabled',!available || !editable || !canPick);
    update(distanceForm,'hidden',!available || !distanceDraft);
    update(get('modelingDistanceValueRow'),'hidden',count!==2);
    update(distanceApply,'hidden',count!==2);
    update(distanceValue,'disabled',!available || count!==2);
    update(distanceApply,'disabled',!available || !distanceDraft?.preview);
    const status=!distanceDraft ? '' : count===0 ? 'Выберите первую точку.' : count===1 ?
      'Точка '+angleRef(distanceDraft.refs[0])+' выбрана. Выберите вторую.' :
      'Точки '+distanceDraft.refs.map(angleRef).join(' и ')+'.';
    update(distanceHint,'textContent',distanceError || status);
  }
  window.sketchDistancePick={
    get open(){return !!distanceDraft && distanceContext();},
    get ready(){return this.open && distanceDraft.refs.length===2 && !distanceApply.disabled;},
    get active(){return !!distanceDraft && distanceDraft.refs.length<2 && distanceContext();},
    pick(ref){
      if(!this.active)return false;
      const point=distancePoint(ref), first=distanceDraft.refs[0];
      if(!point)distanceError='Выберите вершину или центр окружности.';
      else if(first && sameAngleRef(first,ref))distanceError='Выберите другую точку.';
      else{
        const picked={contour:ref.contour,vertex:ref.vertex};
        distanceDraft.refs=first ? [first,picked] : [picked];
        if(first){const a=distancePoint(first); distanceValue.value=String(fieldNumber(Math.hypot(point[0]-a[0],point[1]-a[1])));}
        distanceError='';
      }
      if(distanceDraft?.refs.length===2)previewDistance();
      refreshPolygon();
      if(distanceDraft?.refs.length===2){
        if(window.focusModelingField)window.focusModelingField('modelingDistanceValue'); else distanceValue.focus();
        distanceValue.select?.();
      }
      return true;
    },
    cancel(){if(!cancelDistance())return false; refreshPolygon(); return true;}
  };
  distanceStart.onclick=()=>{
    if(distanceStart.disabled)return;
    cancelDistance();
    const original=fields.shape.value!=='polygon' ?
      {shape:fields.shape.value,rings:polygonContours,constraints:polygonConstraints,active:activeContour,selected:polygonSelected,
        linePaused,polygonError,constraintError,arcIndex} : null;
    if(original && !window.convertSketchToPolygon())return;
    constraintIndex=null;
    showDistance([],null,original);
  };
  distanceCancel.onclick=()=>window.sketchDistancePick.cancel();
  function previewDistance(){
    distanceError='';
    if(!distanceDraft)return;
    distanceDraft.preview=null;
    const value=distanceValue.valueAsNumber;
    if(distanceDraft.refs.length!==2)return;
    if(distanceDraft.index===null && polygonConstraints.length>=4*maxPolygonPoints){
      distanceError='В эскизе достигнут предел числа ограничений.';
      return;
    }
    if(!validDistance(value)){
      if(distanceValue.value)distanceError='Введите положительное расстояние в пределах эскиза.';
      return;
    }
    const [first,second]=distanceDraft.refs;
    const constraints=polygonConstraints.slice();
    constraints[distanceDraft.index ?? constraints.length]={kind:'pointDistance',...first,
      otherContour:second.contour,otherVertex:second.vertex,value};
    const previousError=constraintError;
    const rings=solveContours(polygonContours,constraints);
    if(rings)distanceDraft.preview={rings,constraints};
    else distanceError=constraintError;
    constraintError=previousError;
  }
  distanceValue.oninput=()=>{previewDistance();refreshPolygon();};
  distanceValue.onkeydown=event=>{
    if(event.key==='Enter' || event.key==='Escape'){
      event.preventDefault(); event.stopPropagation();
      if(event.key==='Escape')window.sketchDistancePick.cancel(); else if(!distanceApply.disabled)distanceApply.onclick();
    }
  };
  distanceApply.onclick=()=>{
    if(distanceApply.disabled || !distanceDraft || !distanceContext())return;
    const preview=distanceDraft.preview;
    if(!preview)return;
    polygonContours=preview.rings;
    polygonConstraints=preview.constraints;
    cancelDistance(false);
    refreshDimensionFields();
    refreshPolygon();
  };

  function dimensionTarget(target){
    const {kind,axis,index,contour,vertex}=target;
    const shape=fields.shape.value;
    if(kind==='width' || kind==='height'){
      if(shape==='rectangle' || (shape==='circle' && kind==='width'))
        return {kind,value:fields[kind].valueAsNumber};
      return null;
    }
    if(shape!=='polygon' || drawingCurve)return null;
    if(kind==='angle' || kind==='pointDistance')return Number.isInteger(index) && polygonConstraints[index]?.kind===kind ?
      {kind,index,value:polygonConstraints[index].value} : null;
    if(kind==='constraint'){
      if(!Number.isInteger(index))return null;
      const item=polygonConstraints[index];
      if(item?.kind==='fixed' && (axis===0 || axis===1))
        return {kind,index,axis,value:item.value[axis]};
      if(item?.kind==='distanceU' || item?.kind==='distanceV')return {kind,index,value:item.value};
      return null;
    }
    if(!Number.isInteger(contour))return null;
    const ring=polygonContours[contour];
    if(kind==='diameter' && ring?.kind==='circle')return {kind,contour,value:ring.radius*2};
    if(kind!=='radius' || ring?.kind!=='path' || !Number.isInteger(vertex) ||
       vertex<0 || vertex>=ring.points.length || (!ring.closed && vertex===ring.points.length-1))return null;
    const bulge=ring.bulges[vertex], a=ring.points[vertex], b=ring.points[(vertex+1)%ring.points.length];
    if(!bulge)return null;
    const chord=Math.hypot(b[0]-a[0],b[1]-a[1]);
    return {kind,contour,vertex,bulge,chord,value:chord*(Math.abs(bulge)+1/Math.abs(bulge))/4};
  }
  function sameDimensionDraft(session){
    return session.draft===draft && session.shape===fields.shape.value;
  }
  function restorableDimension(session){
    return sameDimensionDraft(session) && (draft.index===null ||
      sourceRevision(parts.find(part=>part.id===draft.owner))===draft.source);
  }
  function dimensionContext(session){
    return sameDimensionDraft(session) && stage==='sketch' && !locked() && !drawingCurve &&
      session.token===viewer.token && session.source===sourceRevision(chosenPart()) &&
      session.plate===get('plateSelect').value && session.plane===fields.plane.value;
  }
  function refreshDimensionFields(){
    const ring=polygonContours[activeContour];
    if(ring.kind==='circle')setCircleFields(ring);
    if(polygonSelected!==null && ring.kind==='path')setPolygonSelection(polygonSelected);
    if(arcIndex!==null)setArcSegment(arcIndex);
    constraintTargetKey=null;
  }
  function restoreDimension(session){
    const {target}=session;
    if(target.kind==='width' || target.kind==='height')fields[target.kind].value=session.field;
    else{
      polygonContours=session.contours;
      polygonConstraints=session.constraints;
      refreshDimensionFields();
      for(const [field,value] of session.inputs)field.value=value;
      constraintTargetKey=session.constraintTargetKey;
    }
    polygonError=session.polygonError;
    constraintError=session.constraintError;
  }
  function closeDimension(restore){
    const session=dimensionEdit;
    if(!session)return;
    dimensionEdit=null;
    if(restore && restorableDimension(session))restoreDimension(session);
    window.closeSketchDimension?.();
  }
  function changeDimension(session,length){
    const {target}=session;
    const {kind,contour,vertex}=target;
    if(!Number.isFinite(length) || length<0)return 'Введите неотрицательный размер в миллиметрах.';
    if(Math.abs(target.value)===length){
      restoreDimension(session);
      return null;
    }
    if(kind==='width' || kind==='height'){
      if(!(length>0 && length<=10000))return 'Размер профиля должен быть больше 0 и не больше 10 000 мм.';
      fields[kind].value=String(length);
      return null;
    }
    const rings=session.contours.slice(), constraints=session.constraints.slice();
    if(kind==='pointDistance'){
      if(!(length>0 && length<=Math.hypot(20000,20000)))return 'Расстояние должно быть больше 0 и не больше 28 284 мм.';
      constraints[target.index]={...constraints[target.index],value:length};
    }else if(kind==='angle'){
      if(!validAngle(length))return 'Угол должен быть больше 0° и меньше 180°.';
      constraints[target.index]={...constraints[target.index],value:length};
    }else if(kind==='constraint'){
      const c=constraints[target.index];
      const signed=Math.sign(target.value)<0 ? -length : length;
      if(c.kind==='fixed'){
        const point=c.value.map((value,i)=>i===target.axis ? signed : value);
        if(!validPoint(point))return 'Координата должна лежать в пределах ±10 000 мм.';
        constraints[target.index]={...c,value:point};
      }else{
        if(length>20000)return 'Расстояние не может превышать 20 000 мм.';
        constraints[target.index]={...c,value:signed};
      }
    }else if(kind==='diameter'){
      const circle={...rings[contour],radius:length/2};
      if(!validCircle(circle))return 'Диаметр должен быть больше 0 и не больше 20 000 мм.';
      rings[contour]=circle;
    }else{
      const {chord,bulge}=target, twice=2*length;
      if(!length || twice<chord)return 'Радиус не может быть меньше половины хорды.';
      const minor=chord/(twice+Math.sqrt((twice-chord)*(twice+chord)));
      const value=Math.sign(bulge)*(Math.abs(bulge)>1 ? 1/minor : minor);
      const ring=rings[contour];
      const next={...ring,bulges:ring.bulges.map((v,i)=>i===vertex ? value : v)};
      if(!Number.isFinite(value) || !value || !outline(next).length)return 'Проверьте радиус: дуга выходит за допустимые пределы.';
      rings[contour]=next;
    }
    // A refused numeric edit must leave the last accepted geometry and status intact.
    const previousError=constraintError;
    const solved=solveContours(rings,constraints);
    const error=constraintError;
    constraintError=previousError;
    if(!solved)return error;
    const problem=checkClosedContours(null,activeContour,solved);
    if(problem)return problem;
    polygonContours=solved;
    polygonConstraints=constraints;
    polygonError=constraintError='';
    refreshDimensionFields();
    return null;
  }
  window.sketchDimensionEditor={
    begin(target){
      if(dimensionEdit || angleDraft || distanceDraft || locked() || stage!=='sketch' || !target)return null;
      if(draft.index!==null && sourceRevision(chosenPart())!==draft.source)return null;
      const resolved=dimensionTarget(target);
      if(!Number.isFinite(resolved?.value))return null;
      dimensionEdit={target:resolved,draft,token:viewer.token,source:sourceRevision(chosenPart()),
        plate:get('plateSelect').value,plane:fields.plane.value,shape:fields.shape.value,
        field:fields[resolved.kind]?.value,contours:polygonContours,constraints:polygonConstraints,
        inputs:[polygonU,polygonV,circleU,circleV,circleRadius,arcSweep,constraintU,constraintV,constraintValue]
          .map(field=>[field,field.value]),constraintTargetKey,polygonError,constraintError};
      return Math.abs(resolved.value);
    },
    input(value){
      if(!dimensionEdit || !dimensionContext(dimensionEdit)){
        closeDimension(true);
        return 'Эскиз изменился. Откройте размер снова.';
      }
      const error=changeDimension(dimensionEdit,value);
      if(!error)refreshPolygon();
      return error;
    },
    finish(accept){
      const session=dimensionEdit;
      if(!session)return;
      dimensionEdit=null;
      if(!accept || !dimensionContext(session)){
        if(restorableDimension(session))restoreDimension(session);
        refreshPolygon();
      }
    }
  };

  function useStage(next){
    if(stage!==next){closeDimension(true);cancelAngle();cancelDistance();}
    stage=next;
    if(stage==='sketch'){
      tableTools.orbit?.();
      faceOnSync=fields.shape.value==='polygon';
    }
  }
  function unavailable(){
    return !open || get('modelingToggle').matches(':disabled') || sending;
  }
  function locked(){
    return unavailable() || !section.open || (!!draft?.frame && !ownsFaceDraft(chosenPart()));
  }
  function ownsFaceDraft(part){
    return !!part && !part.hidden && !part.cutter && part.id===draft.owner && sourceRevision(part)===draft.source;
  }
  function selectOperations(allowed,value){
    const key=allowed.join(',');
    if(key!==operationsKey){
      operationsKey=key;
      fields.operation.replaceChildren(...allowed.map(key=>new Option(wrapNames[key] ?? names[key],key)));
    }
    fields.operation.value=allowed.includes(value) ? value : allowed[0];
  }
  function selectExtents(value){
    const through=fields.operation.value==='difference';
    const allowed=Object.keys(extentNames).filter(extent=>through || extent!=='throughAll');
    if(extentKey!==through){
      extentKey=through;
      fields.extent.replaceChildren(...allowed.map(key=>new Option(extentNames[key],key)));
    }
    update(fields.extent,'value',allowed.includes(value) ? value : 'blind');
  }
  function extrusionParameters(){
    const operation=fields.operation.value, extent=fields.extent.value;
    if(draft?.wrap){
      const depth=fields.depth.valueAsNumber;
      return Object.hasOwn(wrapNames,operation) && depth>0 && depth<=10000 ? {operation,depth} : null;
    }
    if(!Object.hasOwn(names,operation))return null;
    if(extent==='throughAll')return operation==='difference' ? {operation,extent} : null;
    const depth=fields.depth.valueAsNumber;
    if(!Number.isFinite(depth) || !depth || Math.abs(depth)>10000)return null;
    if(extent==='blind')return {operation,depth};
    if(depth<0)return null;
    if(extent==='symmetric')return {operation,extent,depth};
    const reverseDepth=fields.reverseDepth.valueAsNumber;
    return extent==='twoSided' && reverseDepth>0 && reverseDepth<=10000 ?
      {operation,extent,depth,reverseDepth} : null;
  }
  function patternSources(part,index){
    const steps=part?.features ?? [];
    const through=index ?? ((part?.featureTip ?? steps.length-1)+1);
    return steps.slice(0,through).flatMap((step,i)=>
      step.operation==='difference' && ['rectangle','circle','polygon'].includes(step.shape) ? [[i,step]] : []);
  }
  function patternSourceLabel(index,step){
    const dimension=value=>String(fieldNumber(value)).replace('.',',');
    const cut=step.shape==='circle' ? 'Отверстие Ø'+dimension(step.width) :
      step.shape==='rectangle' ? 'Вырез '+dimension(step.width)+' × '+dimension(step.height) :
      'Вырез · '+(step.curves?.length ?? step.contours?.length ?? 1)+' конт.';
    return (index+1)+'. '+cut+' · '+step.plane;
  }
  function updatePatternSources(sources){
    const rows=sources.map(([i,step])=>[i,patternSourceLabel(i,step)]);
    const key=JSON.stringify(rows);
    if(patternSourceKey!==key){
      patternSourceKey=key;
      const previous=patternSource.value;
      patternSource.replaceChildren(...rows.map(([i,label])=>new Option(label,String(i))));
      if(rows.some(([i])=>String(i)===previous))patternSource.value=previous;
    }
  }
  function sameDirection(left,right){
    return left.every((value,i)=>value===right[i]);
  }
  function beginPattern(index=null,preferred=null,kind='linearPattern'){
    if(unavailable() || !viewer.token)return;
    const part=chosenPart(), old=index===null ? null : part?.features[index];
    const sources=patternSources(part,index);
    if(!sources.length || (index!==null && !Object.hasOwn(patternNames,old?.operation)))return;
    kind=old?.operation ?? kind;
    const circular=kind==='circularPattern';
    const source=old?.sourceFeature ?? preferred ?? sources.at(-1)[0];
    const raw=(circular ? old?.axisDirection : old?.direction) ?? patternAxes[circular ? '+Z' : '+X'];
    const axis=Object.keys(patternAxes).find(key=>sameDirection(raw,patternAxes[key]));
    section.open=true;
    draft={index,owner:part.id,source:sourceRevision(part),pattern:old,patternKind:kind};
    patternPanel.dataset.kind=kind;
    updatePatternSources(sources);
    patternSource.value=String(source);
    patternDirection.value=axis || 'custom';
    patternVector.forEach((field,i)=>field.value=String(raw[i]));
    patternOrigin.forEach((field,i)=>field.value=String(old?.axisOrigin?.[i] ?? 0));
    patternSpacing.value=String(old?.spacing ?? 10);
    patternAngle.value=String(old?.angleDegrees ?? 360);
    patternCount.value=String(old?.count ?? 2);
    useStage('pattern');
    sync(open);
  }
  function samePattern(old,feature){
    return old?.operation===feature.operation && old.sourceFeature===feature.sourceFeature && old.count===feature.count &&
      (feature.operation==='circularPattern' ?
        old.angleDegrees===feature.angleDegrees && sameDirection(old.axisDirection,feature.axisDirection) &&
        sameDirection(old.axisOrigin,feature.axisOrigin) :
        old.spacing===feature.spacing && sameDirection(old.direction,feature.direction));
  }
  function syncPattern(part,blocked,invalidOwner){
    if(!invalidOwner)updatePatternSources(patternSources(part,draft.index));
    const operation=draft.patternKind, circular=operation==='circularPattern';
    const selected=patternSource.value;
    const sourceFeature=selected==='' ? -1 : Number(selected);
    const allowed=!invalidOwner && patternSources(part,draft.index).some(([i])=>i===sourceFeature);
    const custom=patternDirection.value==='custom';
    const direction=custom ? patternVector.map(field=>field.valueAsNumber) : patternAxes[patternDirection.value];
    const validDirection=direction?.every(Number.isFinite) && direction.some(value=>value!==0);
    const spacing=patternSpacing.valueAsNumber, count=patternCount.valueAsNumber;
    const axisOrigin=patternOrigin.map(field=>field.valueAsNumber), angleDegrees=patternAngle.valueAsNumber;
    const validSpacing=spacing>0 && spacing<=10000, validCount=Number.isInteger(count) && count>=2 && count<=128;
    const validOrigin=axisOrigin.every(value=>Math.abs(value)<=10000);
    const validAngle=Number.isFinite(angleDegrees) && angleDegrees!==0 && Math.abs(angleDegrees)<=360;
    const problem=invalidOwner ? 'Выберите исходную деталь и актуальную операцию.' :
      !allowed ? 'Выберите вычитание, которое предшествует массиву.' :
      !validDirection ? 'Укажите ненулевой вектор направления.' :
      circular && !validOrigin ? 'Координаты точки оси должны быть от −10 000 до 10 000 мм.' :
      circular && !validAngle ? 'Укажите ненулевой угол от −360° до 360°.' :
      !circular && !validSpacing ? 'Укажите положительный шаг до 10 000 мм.' :
      !validCount ? 'Укажите целое количество от 2 до 128.' : '';
    const feature=problem ? null : {operation,sourceFeature,count,...(circular ?
      {axisOrigin,axisDirection:direction,angleDegrees} : {direction,spacing})};
    const unchanged=feature && samePattern(draft.pattern,feature);
    const disabled=blocked || invalidOwner || !viewer.token;
    update(patternSource,'disabled',disabled);
    update(patternDirection,'disabled',disabled);
    update(get('modelingPatternDirectionLabel'),'textContent',circular ? 'Локальная ось' : 'Локальное направление');
    update(get('modelingPatternVector'),'hidden',!custom);
    for(const field of patternVector)update(field,'disabled',disabled || !custom);
    update(get('modelingPatternAxisOrigin'),'hidden',!circular);
    update(get('modelingPatternAngleRow'),'hidden',!circular);
    update(get('modelingPatternSpacingRow'),'hidden',circular);
    for(const field of [...patternOrigin,patternAngle])update(field,'disabled',disabled || !circular);
    update(patternSpacing,'disabled',disabled || circular);
    update(patternCount,'disabled',disabled);
    const angularStep=circular && feature ? angleDegrees/(Math.abs(angleDegrees)===360 ? count : count-1) : null;
    const hint=problem || (angularStep===null ? '' : 'Шаг поворота: '+fieldNumber(angularStep)+'°.');
    update(patternHint,'textContent',hint);
    update(patternHint,'hidden',!hint);
    update(applyPattern,'disabled',disabled || !feature || !!unchanged);
    return feature;
  }
  function savedCutMatches(part){
    if(stage!=='extrusion' || !Number.isInteger(draft?.index) || !viewer.token ||
       part?.id!==draft?.owner || sourceRevision(part)!==draft.source ||
       !patternSources(part,null).some(([i])=>i===draft.index))return false;
    const saved={...part.features[draft.index]};
    if(saved.extent==='blind')delete saved.extent;
    const parameters=extrusionParameters();
    if(!parameters)return false;
    const current={...sketch(),...parameters};
    return Object.keys(current).length===Object.keys(saved).length &&
      Object.entries(current).every(([key,value])=>JSON.stringify(value)===JSON.stringify(saved[key]));
  }
  function begin(index, initialStage='sketch',support=null){
    if(locked())return;
    const part=chosenPart(!!support);
    const existing=index===null ? null : part?.features?.[index];
    if(index!==null && (!existing || existing.operation==='mesh'))return;
    if(Object.hasOwn(patternNames,existing?.operation)){beginPattern(index);return;}
    const entry={plane:'XY',shape:'polygon',width:20,height:20,u:0,v:0,offset:0,depth:10,operation:'new',
      extent:'blind',reverseDepth:10,...existing,...support};
    const edge=Object.hasOwn(edgeNames,entry.operation) ? entry.operation : null;
    linePaused=false;
    draft={index,owner:part?.id ?? null,source:sourceRevision(part),edge,originalSize:entry.size,edgeCount:entry.edges?.length ?? 1,
      frame:entry.frame,planeFeature:entry.planeFeature,wrap:Object.hasOwn(wrapNames,entry.operation)};
    if(edge){
      edgeSize.value=String(entry.size);
      edgeInputError='';
      edgePicksNeedReload=false;
      stage='edge';
      sync(open);
      return;
    }
    const face=entry.plane==='face', planeKey=face ? planeLabel(entry) : 'standard';
    if(planeOptionsKey!==planeKey){
      planeOptionsKey=planeKey;
      fields.plane.replaceChildren(...(face ? [new Option(planeKey,'face')] : ['XY','XZ','YZ'].map(name=>new Option(name,name))));
    }
    update(fields.plane.dataset,'linked',String(Number.isInteger(entry.planeFeature)));
    for(const [key,input] of Object.entries(fields)){
      if(key!=='operation' && key!=='extent')input.value=String(entry[key]);
    }
    const rings=entry.shape==='polygon' ? entry.contours ?? [entry.points ?? []] : [[]];
    const curves=entry.shape==='polygon' && entry.curves;
    polygonContours=curves ? curves.map(curve=>curve.kind==='circle' ?
      {...curve,center:curve.center.slice(),closed:true} :
      {...curve,points:curve.points.map(point=>point.slice()),bulges:curve.bulges.slice(),closed:true}) :
      rings.map(points=>({...emptyPath(),points:points.map(point=>point.slice()),
        bulges:points.map(()=>0),closed:entry.shape==='polygon' && points.length>=3}));
    finishDrawing();
    polygonConstraints=entry.shape==='polygon' ? (entry.constraints ?? []).map(c=>
      ({...c,...(Array.isArray(c.value) ? {value:c.value.slice()} : {})})) : [];
    constraintIndex=null;
    constraintError='';
    constraintTargetKey=null;
    selectContour(0);
    polygonError='';
    polygonU.value=polygonV.value='0';
    setPolygonSelection(handles(polygonContours[0]).length ? 0 : null);
    const allowed=draft.wrap ? Object.keys(wrapNames) : face ? ['union','difference','intersection'] : index===0 ? ['new'] : index!==null ? ['union','difference','intersection'] :
      part ? Object.keys(names) : ['new'];
    selectOperations(allowed,entry.operation);
    selectExtents(entry.extent);
    useStage(initialStage);
    sync(open);
  }
  const previewOwner='modeling-feature';
  const refreshPreviewStatus=()=>window.cadPreview &&
    showCadPreviewStatus(get('modelingCadPreviewStatus'),previewOwner);
  window.addEventListener?.('cadpreviewchange',refreshPreviewStatus);
  section.addEventListener?.('toggle',()=>sync(open));

  function pickOwner(){
    const part=chosenPart(true);
    return part && !part.hidden && !part.cutter ? part : null;
  }
  function facePickCurrent(part=pickOwner()){
    return !!facePick && !unavailable() && stage===null && !!part && part.id===facePick.owner &&
      sourceRevision(part)===facePick.source && viewer.token===facePick.token && get('plateSelect').value===facePick.plate;
  }
  function refreshFacePick(){
    sync(open);
    window.syncSceneTools?.();
  }
  function showSketchFields(){
    queueMicrotask(()=>window.focusModelingField?.('modelingSketchShape'));
  }
  window.sketchFacePick={
    get active(){return !!facePick;},
    get tangent(){return !!facePick?.tangent;},
    get available(){return stage===null && !unavailable();},
    toggle(tangent,wrap=false){
      if(facePick){this.cancel();return false;}
      const part=pickOwner();
      if(!this.available || !part || !viewer.token || window.modelingEdge?.picking || window.holeEdgePicker?.picking)return false;
      facePick={owner:part.id,source:sourceRevision(part),token:viewer.token,plate:get('plateSelect').value,tangent,wrap};
      facePickError='';
      tableTools.orbit?.();
      refreshFacePick();
      return true;
    },
    cancel(){
      if(!facePick)return false;
      facePick=null;
      refreshFacePick();
      return true;
    },
    reject(reason){
      if(!facePickCurrent())return false;
      facePickError=reason || (facePick.tangent ? 'Выберите цилиндрическую стенку.' : 'Выберите плоскую грань.');
      refreshFacePick();
      return true;
    },
    accept(hit,frame){
      const part=pickOwner();
      if(!facePickCurrent(part) || hit?.id!==part.id || sourceRevision(hit)!==facePick.source)return false;
      const {origin,x,normal}=frame ?? {};
      if(![origin,x,normal].every(vector=>Array.isArray(vector) && vector.length===3 && vector.every(Number.isFinite)))return false;
      const geometry={origin:origin.slice(),x:x.slice(),normal:normal.slice()};
      const {tangent,wrap}=facePick;
      facePick=null;
      if(tangent){
        if(wrap)pendingWrap={owner:part.id,plate:get('plateSelect').value,token:viewer.token,
          index:(part.featureTip ?? part.features.length-1)+1};
        commit({action:'cad_extrude',part:part.id,index:null,token:viewer.token,feature:{operation:'tangentPlane',frame:geometry},
          ...(wrap ? {requireCylinderAttachment:true} : {})});
      }else{
        section.open=true;
        begin(null,'sketch',{plane:'face',frame:geometry,operation:'union'});
      }
      window.syncSceneTools?.();
      if(!tangent)showSketchFields();
      return true;
    },
  };

  let wrapOptionsKey, wrapProfileKey;
  function hasCylinderSource(part){
    const steps=part?.features ?? [], tip=part?.featureTip ?? steps.length-1;
    return steps.some((step,index)=>index<=tip && step.shape==='circle' &&
      Object.hasOwn(names,step.operation) && step.extent!=='throughAll');
  }
  function activeWrapPlanes(part){
    const steps=part?.features ?? [], tip=part?.featureTip ?? steps.length-1;
    return steps.map((step,index)=>[step,index]).filter(([step,index])=>
      index<=tip && step.operation==='tangentPlane' && step.attachment && step.frame).reverse();
  }
  function selectedWrapProfiles(part){
    const plane=wrapPlane.value==='' ? -1 : Number(wrapPlane.value);
    const steps=part?.features ?? [], tip=part?.featureTip ?? steps.length-1;
    return steps.map((step,index)=>[step,index]).filter(([step,index])=>
      index<=tip && step.planeFeature===plane && ['polygon','rectangle','circle'].includes(step.shape));
  }
  function syncWrapSetup(part,blocked){
    const planes=activeWrapPlanes(part);
    const key=JSON.stringify(planes.map(([,index])=>index));
    if(wrapOptionsKey!==key){
      wrapOptionsKey=key;
      wrapPlane.replaceChildren(...planes.map(([step,index])=>
        new Option('Шаг '+(index+1)+' · цилиндр '+(step.attachment.cylinderFeature+1),String(index))));
    }
    const profiles=selectedWrapProfiles(part);
    const profileKey=JSON.stringify([wrapPlane.value,profiles.map(([,index])=>index)]);
    if(wrapProfileKey!==profileKey){
      wrapProfileKey=profileKey;
      wrapProfile.replaceChildren(new Option('Новый эскиз',''),...profiles.map(([step,index])=>
        new Option('Эскиз шага '+(index+1)+' · '+featureTitle(step),String(index))));
    }
    const hint=get('modelingWrapHint'), hasPlanes=!!planes.length;
    update(hint,'hidden',hasPlanes);
    if(!hasPlanes)update(hint,'textContent','Для обёртки нужно цилиндрическое выдавливание с конечной глубиной. Создайте круглый выступ или вырез в истории детали.');
    update(get('modelingWrapPlaneRow'),'hidden',!hasPlanes);
    update(get('modelingWrapProfileRow'),'hidden',!hasPlanes);
    update(wrapContinue,'hidden',!hasPlanes);
    update(wrapPlane,'disabled',blocked || planes.length<=1);
    update(wrapProfile,'disabled',blocked || !profiles.length);
    update(wrapContinue,'disabled',blocked || !planes.length);
  }
  function openWrapSetup(part){
    section.open=true;
    draft={index:null,owner:part.id,source:sourceRevision(part),wrap:true};
    wrapOptionsKey=wrapProfileKey=undefined;
    useStage('wrapSetup');
  }
  function wrapFocus(){
    if(!get('modelingWrapHint').hidden)return 'modelingWrapHint';
    return wrapPlane.disabled ? wrapProfile.disabled ? 'modelingWrapContinue' : 'modelingWrapProfile' : 'modelingWrapPlane';
  }
  function startWrap(){
    const part=pickOwner();
    if(!window.sketchFacePick.available || !part || !viewer.token)return null;
    const hasPlanes=!!activeWrapPlanes(part).length;
    if(!hasPlanes && hasCylinderSource(part))
      return window.sketchFacePick.toggle(true,true) ? 'modelingFaceSketchHint' : null;
    openWrapSetup(part);
    sync(open);
    return wrapFocus();
  }
  wrapPlane.oninput=()=>sync(open);
  wrapProfile.oninput=()=>sync(open);
  wrapContinue.onclick=()=>{
    if(stage!=='wrapSetup' || wrapContinue.disabled)return;
    const part=pickOwner(), planeFeature=Number(wrapPlane.value);
    const plane=activeWrapPlanes(part).find(([,index])=>index===planeFeature)?.[0];
    if(!plane || part.id!==draft.owner || sourceRevision(part)!==draft.source)return;
    const profile=wrapProfile.value==='' ? null : selectedWrapProfiles(part)
      .find(([,index])=>index===Number(wrapProfile.value))?.[0];
    begin(null,'sketch',{...profile,plane:'face',frame:plane.frame,planeFeature,offset:0,depth:1,operation:'wrapEmboss'});
    showSketchFields();
  };

  function featureRequest(action,args){
    return {action,part:draft.owner,index:draft.index,token:viewer.token,...args};
  }
  function extrusionRequest(data,parameters){
    return featureRequest('cad_extrude',{
      ...(draft.index===null && parameters.operation==='new' ? {part:null} : {}),
      feature:{...data,...parameters}
    });
  }
  function patternRequest(feature){
    const action=feature.operation==='circularPattern' ? 'cad_circular_pattern' : 'cad_linear_pattern';
    return featureRequest(action,{feature});
  }
  function edgeRequestArgs(){
    return featureRequest('edit_edge_feature',{size:edgeSize.valueAsNumber,
      ...(changedEdgePicks() ? {picks:edgePicks(),inputRequest:edgeInput.request} : {})});
  }
  function commit({action,...args}){
    sending=true;
    window.cadPreview?.clear(previewOwner);
    edit(action,args);
    sync(open);
  }
  function clearDraft(){
    cancelAngle();
    cancelDistance();
    closeDimension(false);
    window.cadPreview?.clear(previewOwner);
    discardEdgeInput();
    stage=null;
    draft=null;
    facePick=null;
    sending=false;
  }
  function featureTitle(feature){
    const type=feature.operation==='mesh' ? 'Исходная сетка' : titles[feature.operation] ?? 'Выдавливание';
    return feature.name && feature.name!==type ? type+' · '+feature.name : type;
  }
  function addFeatureIcon(button,icon){
    const namespace='http://www.w3.org/2000/svg';
    const svg=document.createElementNS(namespace,'svg'), use=document.createElementNS(namespace,'use');
    const label=document.createElement('span');
    svg.setAttribute('class','modeling-feature-icon');
    svg.setAttribute('aria-hidden','true');
    use.setAttribute('href','#'+icon+'Icon');
    svg.append(use);
    label.className='modeling-feature-label';
    label.textContent=button.textContent;
    button.dataset.featureIcon=icon;
    button.replaceChildren(svg,label);
  }
  function historyText(value){
    return value.toLocaleLowerCase('ru').replaceAll('ё','е');
  }
  function updateHistory(part,revision,staleSource){
    const features=part?.features ?? [];
    const owner=JSON.stringify([plateKey,part?.id,part?.instance]);
    const changedOwner=historyOwner!==owner;
    if(changedOwner){
      historyOwner=owner;
      historySearch.value='';
      get('modelingOutline').scrollTop=0;
      sketchExpansion.clear();
    }
    const tip=Number.isInteger(part?.featureTip) ? part.featureTip : features.length-1;
    if(changedOwner || historyRevision!==revision){
      historyRevision=revision;
      const generation=++historyGeneration;
      historyRows.clear();
      history.replaceChildren(...features.map((feature,index)=>{
        const row=document.createElement('div'), header=document.createElement('div');
        const kind=feature.operation, isMesh=kind==='mesh', isEdge=Object.hasOwn(edgeNames,kind), isPattern=Object.hasOwn(patternNames,kind);
        const isPlane=kind==='tangentPlane';
        const operation=document.createElement(isMesh ? 'p' : 'button');
        const title=featureTitle(feature);
        const searchText=historyText([kind,title,names[kind],
          kind==='difference' && feature.shape==='circle' ? 'отверстие' : '',
          !isMesh && !isEdge && !isPattern && !isPlane && !Object.hasOwn(wrapNames,kind) ? 'Выдавливание extrude' : '',
          extentNames[feature.extent]].join(' '));
        const item={row,operation,searchText,sketchText:''};
        historyRows.set(index,item);
        row.className='modeling-feature-node';
        header.className='geometry-actions modeling-feature-operation';
        operation.id='modelingEditFeature-'+index;
        operation.textContent=(index+1)+'. '+title;
        if(index===tip){
          operation.textContent+=' · Конец';
          operation.setAttribute('aria-current','step');
        }else if(index>tip){
          operation.textContent+='\nПосле конечной';
          row.classList.add('after-tip');
        }
        if(isMesh){
          operation.className='modeling-feature-mesh';
          row.append(operation);
          return row;
        }
        operation.type='button';
        if(isPlane){
          operation.title=feature.attachment ?
            'Эскиз на плоскости · Привязка к цилиндру из шага '+(feature.attachment.cylinderFeature+1) :
            'Эскиз на плоскости · Фиксированное положение';
          operation.onclick=()=>{
            if(operation.disabled || row.hidden || unavailable() || facePick || stage!==null || generation!==historyGeneration ||
               revision!==sourceRevision(chosenPart()) || index>tip || part.hidden || !viewer.token)return;
            section.open=true;
            begin(null,'sketch',{plane:'face',frame:feature.frame,planeFeature:index,operation:'union'});
            window.syncSceneTools?.();
            showSketchFields();
          };
          item.editStage='tangentPlane';
          addFeatureIcon(operation,featureIcons.tangentPlane);
          row.append(operation);
          return row;
        }
        function openStep(initialStage){
          if(row.hidden || unavailable() || facePick || generation!==historyGeneration || get('plateSelect').value!==plateKey ||
             revision!==sourceRevision(chosenPart()) ||
             (stage!==null && (draft?.source!==revision || draft?.index!==index)))return;
          section.open=true;
          if(stage===null)begin(index,initialStage);
          else{
            useStage(initialStage);
            sync(open);
          }
        }
        const editStage=isEdge ? 'edge' : isPattern ? 'pattern' : 'extrusion';
        item.editStage=editStage;
        operation.onclick=()=>openStep(editStage);
        const icon=featureIcons[kind] ?? 'sketchAdvance';
        if(isPattern){
          const measure=kind==='circularPattern' ? 'угол '+fieldNumber(feature.angleDegrees)+'°' :
            'шаг '+fieldNumber(feature.spacing)+' мм';
          operation.textContent+='\nКоличество: '+feature.count+' · '+measure;
          addFeatureIcon(operation,icon);
          row.append(operation);
          return row;
        }
        if(isEdge){
          const size=(kind==='fillet' ? 'R ' : '')+fieldNumber(feature.size)+' мм';
          const edges=feature.edges?.length ?? 1;
          operation.textContent+='\n'+size+' · '+edges+' '+edgePlural(edges);
          addFeatureIcon(operation,icon);
          row.append(operation);
          return row;
        }
        const toggle=document.createElement('button'), sketch=document.createElement('button');
        toggle.type=sketch.type='button';
        toggle.id='modelingToggleSketch-'+index;
        sketch.id='modelingEditSketch-'+index;
        sketch.className='modeling-feature-sketch';
        toggle.setAttribute('aria-controls',sketch.id);
        const curveText=feature.curves?.length ?
          'Контуры · окр.: '+feature.curves.filter(ring=>ring.kind==='circle').length+
          ' · дуг: '+feature.curves.reduce((sum,ring)=>sum+(ring.bulges?.filter(Boolean).length ?? 0),0) : '';
        const shape=feature.shape==='polygon' ? (curveText || (feature.contours ?
          'Ломаная · '+feature.contours.length+' конт.' : 'Ломаная · '+(feature.points?.length ?? 0)+' верш.')) :
          feature.shape==='circle' ? 'Круг Ø'+fieldNumber(feature.width) : 'Прямоугольник';
        sketch.textContent='Эскиз · '+planeLabel(feature)+(feature.sketchName ? ' · '+feature.sketchName : '')+'\n'+shape;
        sketch.title='Открыть эскиз операции '+(index+1);
        sketch.onclick=()=>{if(!sketch.hidden)openStep('sketch');};
        toggle.onclick=()=>{
          if(toggle.disabled || row.hidden || generation!==historyGeneration)return;
          sketchExpansion.set(index,sketch.hidden);
          sync(open);
        };
        item.toggle=toggle;
        item.sketch=sketch;
        item.sketchText=historyText([sketch.textContent,'sketch',feature.shape].join(' '));
        addFeatureIcon(operation,icon);
        addFeatureIcon(sketch,'edit');
        header.append(toggle,operation);
        row.append(header,sketch);
        return row;
      }));
    }
    const query=historyText(historySearch.value).trim();
    const tokens=query ? query.split(/\s+/) : [];
    let matches=0;
    for(const [index,{row,operation,toggle,sketch,editStage,searchText,sketchText}] of historyRows){
      let childMatch=false;
      const visible=tokens.every(token=>{
        const number=token.match(/^[#№]?(\d+)\.?$/);
        if(number)return Number(number[1])===index+1;
        if(searchText.includes(token))return true;
        if(!sketchText.includes(token))return false;
        childMatch=true;
        return true;
      });
      update(row,'hidden',!visible);
      if(visible)matches++;
      if(!editStage)continue;
      const selected=!staleSource && draft?.owner===part?.id && draft?.index===index;
      const disabled=unavailable() || !!facePick || (stage!==null && !selected) ||
        (editStage==='tangentPlane' && (index>tip || part.hidden || !viewer.token));
      for(const [button,pressed] of [[operation,selected && stage===editStage],[sketch,selected && stage==='sketch']]){
        if(!button)continue;
        if(button.getAttribute('aria-pressed')!==String(pressed))button.setAttribute('aria-pressed',String(pressed));
        update(button,'disabled',disabled);
      }
      if(!toggle)continue;
      const revealSketch=visible && childMatch;
      const expanded=selected || revealSketch || (sketchExpansion.get(index) ?? features.length<=6);
      if(toggle.getAttribute('aria-expanded')!==String(expanded))toggle.setAttribute('aria-expanded',String(expanded));
      update(toggle,'textContent',expanded ? '▾' : '▸');
      update(toggle,'title',selected ? 'Открытая операция' : revealSketch ? 'Эскиз соответствует поиску' :
        (expanded ? 'Свернуть' : 'Раскрыть')+' эскиз операции '+(index+1));
      update(toggle,'disabled',selected || revealSketch);
      update(sketch,'hidden',!expanded);
    }
    const heading=part ? 'Построение · '+part.name : 'История построения';
    update(get('modelingFeatureTitle'),'textContent',heading);
    update(historySection,'title',heading);
    update(historySection,'hidden',!features.length);
    update(historyEmpty,'hidden',!query || !features.length || matches>0);
  }
  function edgePlural(count){
    const digit=count%10, lastTwo=count%100;
    return lastTwo>=11 && lastTwo<=14 ? 'рёбер' : digit===1 ? 'ребро' : digit>=2 && digit<=4 ? 'ребра' : 'рёбер';
  }
  function edgeInputContext(){
    const part=chosenPart();
    return stage==='edge' && open && section.open && viewer.token && draft?.owner && !window.plateLocked && !part?.hidden &&
      sourceRevision(part)===draft.source;
  }
  function discardEdgeInput(){
    if(!edgeInput)return;
    const {request,active,data}=edgeInput;
    edgeInput=null;
    if(active && data)viewer.setEdgeFeaturePreview(null);
    post({cmd:'release_edge_input',request});
  }
  function pauseEdgeInput(){
    if(!edgeInput?.active)return;
    if(!edgeInput.data)discardEdgeInput();
    else{
      edgeInput.active=false;
      viewer.setEdgeFeaturePreview(null);
    }
    sync(open);
    window.syncSceneTools?.();
  }
  function edgePickKey(pick){
    return pick.key ?? viewer.edgeFeaturePickKey?.(pick) ?? pick.face+':'+pick.edge;
  }
  function edgePicks(){
    return [...(edgeInput?.picks?.values() ?? [])].map(({face,edge})=>({face,edge}));
  }
  function changedEdgePicks(){
    if(!edgeInput?.data)return false;
    return !!edgeInput.data.missing || edgeInput.original.size!==edgeInput.picks.size ||
      [...edgeInput.picks.keys()].some(key=>!edgeInput.original.has(key));
  }
  function refreshEdgePicks(){
    if(edgeInput?.active)viewer.setEdgeFeaturePreviewMarks(edgePicks());
    sync(open);
    window.syncSceneTools?.();
  }
  function updateEdgeInput(disabled,problem){
    const ready=!!edgeInput?.data, pending=!!edgeInput && !ready;
    const working=!!edgeInput?.active;
    const previous=draft.edgeCount;
    const missing=edgeInput?.data?.missing ?? 0;
    const hidden=!!chosenPart()?.hidden;
    const message=problem || edgeInputError ||
      (hidden ? 'Покажите деталь, чтобы выбрать рёбра.' : '') ||
      (pending ? 'Загрузка формы до операции…' :
      missing ? 'Не найдено исходных рёбер: '+missing+'. Выберите рёбра заново на форме до операции.' :
      working ? 'Выбирайте рёбра на форме до операции. Повторный щелчок снимает ребро.' :
      'В операции: '+previous+' '+edgePlural(previous)+'.');
    update(edgeHint,'textContent',message);
    update(edgeHint,'hidden',false);
    update(edgeSelection,'hidden',!ready);
    update(pickEdgeSet,'disabled',disabled || hidden);
    update(pickEdgeSet,'textContent',working ? 'Завершить выбор' : 'Изменить набор рёбер');
    const pressed=String(working);
    if(pickEdgeSet.getAttribute('aria-pressed')!==pressed)pickEdgeSet.setAttribute('aria-pressed',pressed);
    syncEdgeList(edgePicks(),disabled);
    const size=edgeSize.valueAsNumber, changed=changedEdgePicks();
    update(applyEdge,'disabled',disabled || pending || edgePicksNeedReload || !(size>0 && size<=10000) ||
      (ready && !edgeInput.picks.size) || (size===draft.originalSize && !changed));
  }
  function updatePreview(data,part,parameters,local,pattern){
    const inSketch=stage==='sketch', isPolygon=data.shape==='polygon';
    const validPlane=Object.hasOwn(axes,data.plane) && Math.abs(data.offset)<=10000;
    const active=open && section.open && !sending && (inSketch || stage==='extrusion') &&
      (inSketch && isPolygon ? validPlane : validSketch(data)) && (!local || !!part);
    const feature=isPolygon ? polygonPreview(data) : {...data,gridStep:profileGridStep()};
    const patternProfile=stage==='pattern' && open && section.open && !sending && pattern && part && viewer.token ? {
      stage:'pattern',feature:part.features[pattern.sourceFeature],part,
      pattern:pattern.operation==='circularPattern' ? pattern :
        {direction:pattern.direction,spacing:pattern.spacing,count:pattern.count}
    } : null;
    const profile=patternProfile ?? (active && (inSketch || (!draft?.wrap && parameters && parameters.extent!=='throughAll')) ? {
      feature:inSketch ? feature : {...feature,...parameters},stage:inSketch ? 'sketch' : 'extrude',
      part:local ? part : null
    } : null);
    const key=JSON.stringify([viewer.token,profile]);
    if(previewKey!==key){
      previewKey=key;
      viewer.setFeaturePreview?.(profile);
    }
  }
  function sync(panelOpen){
    open=panelOpen;
    const plate=get('plateSelect').value;
    if(plate!==plateKey){
      if(plateKey!==undefined)clearDraft();
      plateKey=plate;
    }
    if(facePick && (!facePickCurrent() || window.modelingEdge?.picking || window.holeEdgePicker?.picking))facePick=null;
    update(faceSketchHint,'hidden',!facePick);
    if(facePick)update(faceSketchHint,'textContent',facePickError || (facePick.wrap ?
      'Для обёртки нужна касательная плоскость. Щёлкните по стенке цилиндра, затем снова выберите «Обёртка».' : facePick.tangent ?
      'Щёлкните по цилиндрической стенке в точке касания. Esc отменяет выбор.' :
      'Щёлкните по плоской грани выбранной детали. Esc отменяет выбор.'));
    if(dimensionEdit && !dimensionContext(dimensionEdit))closeDimension(true);
    if(angleDraft && !angleContext())cancelAngle();
    if(distanceDraft && !distanceContext())cancelDistance();
    const part=chosenPart(stage==='wrapSetup' || !!draft?.frame);
    if(pendingWrap){
      const owner=pickOwner();
      if(!open || owner?.id!==pendingWrap.owner || plate!==pendingWrap.plate)pendingWrap=null;
      else if(pendingWrap.revision && viewer.token && viewer.token!==pendingWrap.token && !unavailable()){
        const next=pendingWrap;
        pendingWrap=null;
        if(stage===null && sourceRevision(owner)===next.revision){
          openWrapSetup(owner);
          queueMicrotask(()=>window.focusModelingField?.(wrapFocus()));
        }
      }
    }
    if(stage==='wrapSetup' && (!open || !pickOwner() || part?.id!==draft.owner || sourceRevision(part)!==draft.source))clearDraft();
    const idle=stage===null, isSketch=stage==='sketch', isExtrusion=stage==='extrusion', isEdge=stage==='edge';
    const isWrapSetup=stage==='wrapSetup', wrap=!!draft?.wrap;
    const isPattern=stage==='pattern';
    const blocked=locked();
    if(edgeInput && (!edgeInputContext() || viewer.token!==edgeInput.token)){
      if(changedEdgePicks()){
        edgePicksNeedReload=true;
        edgeInputError='Выберите рёбра заново: исходная форма больше не открыта.';
      }
      discardEdgeInput();
    }
    const revision=sourceRevision(part);
    const staleSource=!!draft?.owner && part?.id===draft.owner && revision!==draft.source;
    updateHistory(part,revision,staleSource);
    if(isExtrusion && !wrap)selectExtents(fields.extent.value);
    const operation=fields.operation.value, extent=fields.extent.value;
    const parameters=isExtrusion ? extrusionParameters() : null;
    const newFeature=draft?.index===null && (isSketch || isExtrusion || isPattern);
    update(get('modelingDraftRow'),'hidden',!newFeature);
    if(newFeature){
      update(get('modelingDraftName'),'textContent',isPattern ? patternNames[draft.patternKind] :
        wrap ? 'Обёртка' : isSketch ? 'Новый эскиз' : 'Новое выдавливание');
      const plane=planeLabel({plane:fields.plane.value,planeFeature:draft.planeFeature});
      const detail=extent==='blind' ? fields.depth.value+' мм' : extentNames[extent];
      update(get('modelingDraftDetail'),'textContent',isPattern ? 'Черновик' :
        isSketch ? 'Плоскость '+plane+' · Черновик' :
        plane+' · '+detail+' · Черновик');
    }
    update(section,'hidden',idle);
    update(startPanel,'hidden',!idle || !!facePick);
    update(wrapSetup,'hidden',!isWrapSetup);
    if(isWrapSetup)syncWrapSetup(part,blocked);
    update(sketchPanel,'hidden',!isSketch);
    update(extrudePanel,'hidden',!isExtrusion);
    update(edgePanel,'hidden',!isEdge);
    update(patternPanel,'hidden',!isPattern);
    const patternUnavailable=unavailable() || !idle || !viewer.token || !patternSources(part,null).length;
    update(startPattern,'disabled',patternUnavailable);
    update(startCircularPattern,'disabled',patternUnavailable);
    const useSavedCut=savedCutMatches(part);
    update(patternFromSource,'hidden',!useSavedCut);
    update(patternFromSource,'disabled',blocked || !useSavedCut);
    const edgeCreation=get('modelingEdge');
    if(edgeCreation.hidden!==isEdge){
      edgeCreation.hidden=isEdge;
      if(isEdge)window.modelingEdge?.cancel();
    }
    update(cancel,'textContent',isEdge ?
      (edgeSize.valueAsNumber===draft.originalSize && !changedEdgePicks() ? 'Закрыть' : 'Отменить правку') : 'Отменить построение');
    update(cancel,'hidden',idle);
    update(start,'disabled',unavailable() || !!facePick);
    update(cancel,'disabled',unavailable() || !section.open);
    const removable=Number.isInteger(draft?.index) && draft.index>0;
    update(remove,'hidden',!removable);
    update(remove,'disabled',!removable || blocked || part?.id!==draft.owner || staleSource || !viewer.token);
    const data=sketch(), circular=data.shape==='circle', isPolygon=data.shape==='polygon';
    update(get('modelingSketchSizeFields'),'hidden',isPolygon);
    update(get('modelingSketchCenterFields'),'hidden',isPolygon);
    syncPolygonControls(isPolygon,blocked);
    syncAngleControls(blocked);
    syncDistanceControls(blocked);
    update(sketchView,'disabled',blocked || !isSketch);
    update(get('modelingSketchHeightRow'),'hidden',circular);
    update(get('modelingSketchOffsetRow'),'hidden',wrap);
    update(get('modelingSketchWidthLabel'),'textContent',circular ? 'Диаметр' : 'Ширина u');
    update(out,'textContent',axes[data.plane] ?? '');
    for(const key of ['plane','shape','width','height','u','v','offset']){
      update(fields[key],'disabled',blocked || !isSketch || (key==='height' && circular) || (key==='plane' && data.plane==='face') || (key==='offset' && wrap) ||
        (isPolygon && ['width','height','u','v'].includes(key)));
    }
    update(advance,'textContent',wrap ? 'Продолжить к обёртке' : 'Продолжить к выдавливанию');
    update(advance,'disabled',blocked || !isSketch || !validSketch(data));
    update(back,'disabled',blocked || !isExtrusion);
    const through=!wrap && extent==='throughAll', twoSided=!wrap && extent==='twoSided';
    update(get('modelingExtrudeExtentRow'),'hidden',wrap);
    update(get('modelingExtrudeDepthRow'),'hidden',through);
    update(get('modelingExtrudeReverseDepthRow'),'hidden',!twoSided);
    update(get('modelingExtrudeDepthLabel'),'textContent',extent==='symmetric' ? 'Полная длина, мм' :
      twoSided ? 'По оси, мм' : 'Глубина, мм');
    update(fields.depth,'min',!wrap && extent==='blind' ? '-10000' : '0');
    update(fields.depth,'disabled',blocked || !isExtrusion || through);
    update(fields.reverseDepth,'disabled',blocked || !isExtrusion || !twoSided);
    update(fields.extent,'disabled',blocked || !isExtrusion || wrap);
    update(fields.operation,'disabled',blocked || !isExtrusion || fields.operation.options.length<=1);
    const local=!!draft && (isPattern || draft.index!==null || operation!=='new');
    const invalidOwner=local && (draft.owner!==part?.id || staleSource || (!!draft.frame && !ownsFaceDraft(part)));
    const modeHint=wrap ? operation==='wrapCut' ? 'Глубина выреза от поверхности внутрь материала.' :
      'Высота выступа от поверхности наружу.' : extent==='symmetric' ? 'По половине полной длины с каждой стороны эскиза.' :
      twoSided ? 'Укажите две положительные глубины от плоскости эскиза.' :
      through ? 'Вырез пройдёт насквозь в обе стороны от плоскости эскиза.' :
      local ? 'Отрицательная глубина меняет направление.' :
      data.plane==='XY' ? 'Положительная глубина выдавливает вверх (+Z). Отрицательная меняет направление.' :
      'Положительная глубина следует оси выдавливания. Отрицательная меняет направление.';
    const hint=local && staleSource ? 'История детали изменилась. Отмените черновик и снова откройте операцию.' :
      invalidOwner ? 'Выберите исходную деталь, чтобы применить построение.' :
      (local ? 'Координаты эскиза локальны для выбранной детали. ' : '')+modeHint;
    const inserting=local && draft?.index===null && Number.isInteger(part?.featureTip) &&
      part.featureTip<part.features.length-1;
    update(get('modelingExtrudeHint'),'textContent',inserting ? hint+' Операция добавится после конечной.' : hint);
    update(apply,'textContent',wrap ? 'Применить обёртку' : 'Выдавить');
    update(apply,'disabled',blocked || !isExtrusion || !validSketch(data) || invalidOwner || !parameters);
    if(isEdge){
      const problem=invalidOwner ? hint : '';
      update(get('modelingEdgeFeatureTitle'),'textContent',edgeNames[draft.edge]);
      update(get('modelingEdgeFeatureLabel'),'textContent',draft.edge==='fillet' ? 'Радиус, мм' : 'Ширина, мм');
      const disabled=blocked || invalidOwner || !viewer.token;
      update(edgeSize,'disabled',disabled);
      updateEdgeInput(disabled,problem);
    }
    const pattern=isPattern ? syncPattern(part,blocked,invalidOwner) : null;
    const request=!apply.disabled ? extrusionRequest(data,parameters) :
      isPattern && !applyPattern.disabled ? patternRequest(pattern) :
      isEdge && !applyEdge.disabled && !edgeInput?.active ? edgeRequestArgs() : null;
    if(request)window.cadPreview?.request(previewOwner,request);
    else window.cadPreview?.clear(previewOwner);
    updatePreview(data,invalidOwner ? null : part,parameters,local,blocked ? null : pattern);
    if(faceOnSync){
      faceOnSync=false;
      if(open && isSketch && isPolygon)viewer.faceSketchPlane?.();
    }
    window.refreshSketchProfile?.();
  }

  window.sketchProfileState=()=>{
    if(!open || !section.open || stage!=='sketch' || (!!draft.frame && !ownsFaceDraft(chosenPart())))return null;
    const data=sketch();
    if(data.shape==='polygon')return polygonPreview(data);
    if(!validSketch(data))return null;
    return {plane:data.plane,planeLabel:planeLabel(data),frame:data.frame,planeFeature:data.planeFeature,
      shape:data.shape,center:[data.u,data.v],size:[data.width,data.height],
      radius:data.width/2,offset:data.offset,gridStep:profileGridStep()};
  };
  window.sketchProfileSet=({center,size,radius})=>{
    if(locked() || stage!=='sketch' || fields.shape.value==='polygon')return;
    const values={u:center?.[0],v:center?.[1],width:size?.[0],height:size?.[1]};
    if(fields.shape.value==='circle' && Number.isFinite(radius))values.width=2*radius;
    for(const [key,value] of Object.entries(values)){
      const dimension=key==='width' || key==='height';
      if(Number.isFinite(value) && Math.abs(value)<=10000 && (!dimension || value>0))
        fields[key].value=String(fieldNumber(value));
    }
    sync(open);
    window.syncSceneTools?.();
  };
  window.convertSketchToPolygon=()=>{
    if(locked() || stage!=='sketch')return false;
    const profile=sketch();
    if(profile.shape==='polygon')return true;
    if(!validSketch(profile))return false;
    const {u,v,width}=profile;
    const points=profile.shape==='rectangle' ? rectanglePoints(profile) : [];
    if(profile.shape==='rectangle' && !points.every(validPoint))return false;
    polygonContours=profile.shape==='circle' ? [{kind:'circle',center:[u,v],radius:width/2,closed:true}] :
      [{kind:'path',points,bulges:[0,0,0,0],closed:true}];
    fields.shape.value='polygon';
    finishDrawing();
    linePaused=false;
    polygonConstraints=[];
    constraintIndex=null;
    constraintError='';
    selectContour(0);
    polygonError='';
    faceOnSync=true;
    refreshPolygon();
    return true;
  };
  window.sketchPolygonAction=polygonAction;
  window.setFeatureCenter=(u,v)=>fields.shape.value==='polygon' ?
    polygonAction({type:'append',point:[u,v]}) : window.sketchProfileSet({center:[u,v]});
  sketchView.onclick=()=>{if(!sketchView.disabled)viewer.faceSketchPlane?.();};
  contourSelect.oninput=()=>polygonAction({type:'select',index:null,contour:Number(contourSelect.value)});
  newContour.onclick=()=>polygonAction({type:'newContour'});
  beginLine.onclick=()=>{
    if(beginLine.disabled)return;
    abortDrawing();
    linePaused=false;
    polygonError='';
    if(!polygonContours[activeContour].closed || !polygonAction({type:'newContour'}))refreshPolygon();
  };
  beginCircle.onclick=()=>{
    if(beginCircle.disabled)return;
    abortDrawing();
    linePaused=false;
    drawingCurve='circle';
    polygonError='';
    const ring=polygonContours[activeContour];
    const center=ring.kind==='circle' ? ring.center : ring.points.at(-1) ?? [0,0];
    setCircleFields({center,radius:ring.kind==='circle' ? ring.radius : 5});
    refreshPolygon();
  };
  beginArc.onclick=()=>{
    if(beginArc.disabled)return;
    abortDrawing();
    const saved={contours:polygonContours,active:activeContour,selected:polygonSelected};
    if(polygonContours[activeContour].closed && !polygonAction({type:'newContour'}))return;
    arcDraftBase=saved;
    linePaused=false;
    drawingCurve='arc';
    polygonU.value=polygonV.value='';
    polygonError='';
    refreshPolygon();
  };
  for(const [tool,button] of [['rectangle',beginRectangle],['slot',beginSlot]]){
    button.onclick=()=>{
      if(button.disabled)return;
      abortDrawing();
      drawingCurve=tool;
      linePaused=false;
      polygonU.value=polygonV.value='';
      polygonError='';
      refreshPolygon();
    };
  }
  window.stopSketchDrawing=()=>{
    if(window.sketchAnglePick.cancel() || window.sketchDistancePick.cancel())return true;
    if(locked() || stage!=='sketch' || fields.shape.value!=='polygon' ||
       (!drawingCurve && (linePaused || polygonContours[activeContour].closed)))return false;
    abortDrawing();
    linePaused=true;
    polygonError='';
    const ring=polygonContours[activeContour];
    if(ring.kind==='circle')setCircleFields(ring);
    refreshPolygon();
    return true;
  };
  cancelCurve.onclick=()=>{if(!cancelCurve.disabled)window.stopSketchDrawing();};
  for(const field of [circleU,circleV,circleRadius,arcSweep])field.oninput=()=>{polygonError='';sync(open);};
  applyCircle.onclick=()=>{
    if(applyCircle.disabled)return;
    polygonError='';
    saveCircle(circleValue(),drawingCurve==='circle');
    refreshPolygon();
  };
  arcSegment.oninput=()=>{
    setArcSegment(Number(arcSegment.value));
    sync(open);
  };
  applyArc.onclick=()=>{
    if(applyArc.disabled)return;
    const ring=polygonContours[activeContour];
    const bulge=Math.tan(arcSweep.valueAsNumber*Math.PI/720);
    const updated={...ring,bulges:ring.bulges.map((value,index)=>index===arcIndex ? bulge : value)};
    replaceContour({...updated,closed:ring.closed && canClose(updated)});
    if(bulge)dropEdgeConstraints(arcIndex);
    polygonError='';
    refreshPolygon();
  };
  removeContour.onclick=()=>polygonAction({type:'removeContour'});
  vertices.oninput=()=>polygonAction({type:'select',index:vertices.value==='' ? null : Number(vertices.value)});
  polygonU.oninput=polygonV.oninput=()=>{polygonError='';sync(open);};
  polygonU.onkeydown=polygonV.onkeydown=event=>{
    if(event.key==='Enter'){event.preventDefault();event.stopPropagation();}
  };
  addVertex.onclick=()=>polygonAction({type:'append',point:numericVertex(),explicit:true});
  moveVertex.onclick=()=>polygonAction({type:'move',index:polygonSelected,point:numericVertex()});
  removeVertex.onclick=()=>polygonAction({type:'remove',index:polygonSelected});
  closePolygon.onclick=()=>polygonAction({type:polygonContours[activeContour].closed ? 'open' : 'close'});
  start.onclick=()=>begin(null);
  historySearch.oninput=()=>sync(open);
  historySearch.onkeydown=event=>{
    if(event.key!=='Escape' || !historySearch.value)return;
    event.preventDefault();
    event.stopPropagation();
    historySearch.value='';
    sync(open);
  };
  for(const field of [...Object.values(fields),edgeSize])field.oninput=()=>sync(open);
  fields.extent.oninput=()=>{
    if(['symmetric','twoSided'].includes(fields.extent.value) && fields.depth.valueAsNumber<0)
      fields.depth.value=String(-fields.depth.valueAsNumber);
    sync(open);
  };
  constraintList.oninput=()=>{
    const index=constraintList.value==='' ? null : Number(constraintList.value);
    cancelAngle();
    cancelDistance();
    const selected=polygonConstraints[index];
    if(selected){
      if(activeContour!==selected.contour)selectContour(selected.contour);
      setPolygonSelection(selected.vertex);
    }
    constraintIndex=index;
    constraintError='';
    constraintTargetKey=null;
    if(selected?.kind==='angle'){
      showAngle([{contour:selected.contour,vertex:selected.vertex},
        {contour:selected.otherContour,vertex:selected.otherVertex}],index);
    }else if(selected?.kind==='pointDistance'){
      showDistance([{contour:selected.contour,vertex:selected.vertex},
        {contour:selected.otherContour,vertex:selected.otherVertex}],index);
    }else refreshPolygon();
  };
  constraintKind.oninput=()=>{
    constraintError='';
    if(constraintIndex!==null){
      const kind=constraintKind.value;
      const selection=constraintSelection(), axis=kind==='distanceV' ? 1 : 0;
      const {point,ends}=selection;
      constraintU.value=point ? String(fieldNumber(point[0])) : '';
      constraintV.value=point ? String(fieldNumber(point[1])) : '';
      constraintValue.value=ends && point ? String(fieldNumber(ends[axis]-point[axis])) : '';
      constraintTargetKey=JSON.stringify([activeContour,polygonSelected,constraintIndex,kind]);
    }else constraintTargetKey=null;
    refreshPolygon();
  };
  for(const field of [constraintValue,constraintU,constraintV])field.oninput=()=>{
    constraintError='';sync(open);
  };
  applyConstraint.onclick=()=>{
    if(applyConstraint.disabled)return;
    const kind=constraintKind.value;
    const constraint={kind,contour:activeContour,vertex:polygonSelected};
    if(kind==='fixed')constraint.value=[constraintU.valueAsNumber,constraintV.valueAsNumber];
    else if(kind==='distanceU' || kind==='distanceV')constraint.value=constraintValue.valueAsNumber;
    const next=polygonConstraints.slice(), index=constraintIndex ?? next.length;
    if(next.some((c,i)=>i!==index && c.kind===kind && c.contour===constraint.contour && c.vertex===constraint.vertex)){
      constraintError='Эта связь уже есть. Выберите её в списке для редактирования.';
      refreshPolygon();
      return;
    }
    next[index]=constraint;
    if(applySolvedContours(polygonContours,next)){
      constraintIndex=index;
      constraintTargetKey=null;
      setPolygonSelection(polygonSelected);
      const ring=polygonContours[activeContour];
      if(ring.kind==='circle')setCircleFields(ring);
    }
    refreshPolygon();
  };
  removeConstraint.onclick=()=>{
    if(removeConstraint.disabled)return;
    if(applySolvedContours(polygonContours,polygonConstraints.filter((_,index)=>index!==constraintIndex))){
      constraintIndex=null;
      constraintTargetKey=null;
    }
    refreshPolygon();
  };
  fields.plane.oninput=()=>{
    if(Object.hasOwn(compoundToolSteps,drawingCurve)){
      abortDrawing();
      polygonError='';
    }
    faceOnSync=stage==='sketch' && fields.shape.value==='polygon';
    sync(open);
  };
  fields.shape.oninput=()=>{
    abortDrawing();
    polygonError='';
    faceOnSync=stage==='sketch' && fields.shape.value==='polygon';
    sync(open);
  };
  for(const field of [get('sketchGridEnabled'),get('sketchGridSize')]){
    for(const event of ['input','change'])field?.addEventListener?.(event,()=>refreshPolygon());
  }
  edgeSize.onkeydown=event=>{if(event.key==='Enter')applyEdge.click();};
  advance.onclick=()=>{
    sync(open);
    if(advance.disabled)return;
    stage='extrusion';
    sync(open);
  };
  back.onclick=()=>{
    if(back.disabled)return;
    useStage('sketch');
    sync(open);
  };
  cancel.onclick=()=>{
    if(cancel.disabled)return;
    clearDraft();
    sync(open);
  };
  startPattern.onclick=()=>{if(!startPattern.disabled)beginPattern();};
  startCircularPattern.onclick=()=>{if(!startCircularPattern.disabled)beginPattern(null,null,'circularPattern');};
  patternFromSource.onclick=()=>{
    if(!patternFromSource.disabled && savedCutMatches(chosenPart()))beginPattern(null,draft.index);
  };
  for(const field of [patternSource,patternDirection,...patternVector,...patternOrigin,patternSpacing,patternAngle,patternCount])
    field.oninput=()=>sync(open);
  applyPattern.onclick=()=>{
    sync(open);
    if(stage!=='pattern' || applyPattern.disabled)return;
    commit(patternRequest(syncPattern(chosenPart(),false,false)));
  };
  apply.onclick=()=>{
    sync(open);
    if(apply.disabled)return;
    commit(extrusionRequest(sketch(),extrusionParameters()));
  };
  pickEdgeSet.onclick=()=>{
    sync(open);
    if(pickEdgeSet.disabled)return;
    if(edgeInput?.active){pauseEdgeInput();return;}
    window.holeEdgePicker?.cancel();
    window.solidTools?.cancelPick();
    tableTools.orbit();
    get('view').focus();
    edgeInputError='';
    window.cadPreview?.clear(previewOwner);
    if(edgeInput?.data){
      edgeInput.active=true;
      viewer.setEdgeFeaturePreview(edgeInput.data);
      refreshEdgePicks();
    }else{
      const request=++edgeRequest, token=viewer.token, part=draft.owner, index=draft.index;
      edgeInput={request,token,part,index,active:true};
      post({cmd:'edge_feature_input',part,index,token,request});
      sync(open);
    }
  };
  window.modelingEdgeFeaturePick={
    get picking(){return !!edgeInput?.active && edgeInputContext() && !locked();},
    get picks(){return edgePicks();},
    pause:pauseEdgeInput,
    pick(x,y){
      if(!this.picking || !edgeInput.data)return;
      const hit=viewer.pickEdgeFeaturePreview(x,y);
      edgeInputError=!hit ? 'Щёлкните рядом с ребром исходной формы.' :
        toggleModellingEdge(edgeInput.picks,edgePickKey(hit),hit) ? '' :
        'Можно выбрать не более '+MAX_MODELLING_EDGE_PICKS+' рёбер.';
      refreshEdgePicks();
    }
  };
  removeEdgePick.onclick=()=>{
    if(removeEdgePick.disabled || !edgeInput?.data)return;
    edgeInput.picks.delete([...edgeInput.picks.keys()][Number(edgeList.value)]);
    edgeInputError='';refreshEdgePicks();
  };
  clearEdgePicks.onclick=()=>{
    if(clearEdgePicks.disabled || !edgeInput?.data)return;
    edgeInput.picks.clear();edgeInputError='';refreshEdgePicks();
  };
  applyEdge.onclick=()=>{
    sync(open);
    if(stage!=='edge' || applyEdge.disabled)return;
    sending=true;
    if(edgeInput?.active)pauseEdgeInput();
    tableTools.preserveCamera?.();
    commit(edgeRequestArgs());
  };
  remove.onclick=()=>{
    sync(open);
    if(remove.disabled)return;
    sending=true;
    if(edgeInput?.active)pauseEdgeInput();
    commit(featureRequest('remove_feature',{}));
  };
  host.onMessage(message=>{
    if(message.edgeFeatureInput){
      const data=message.edgeFeatureInput;
      if(!edgeInput || data.request!==edgeInput.request || data.token!==viewer.token ||
         data.part!==edgeInput.part || data.index!==edgeInput.index || !edgeInputContext()){
        post({cmd:'release_edge_input',request:data.request});
        return;
      }
      if(data.error){
        discardEdgeInput();
        edgeInputError=data.error;
      }else{
        edgeInput.data=data;
        edgePicksNeedReload=false;
        viewer.setEdgeFeaturePreview(data);
        edgeInput.picks=new Map(data.picks.map(pick=>[edgePickKey(pick),pick]));
        edgeInput.original=new Set(edgeInput.picks.keys());
        viewer.setEdgeFeaturePreviewMarks(edgePicks());
      }
      sync(open);
      window.syncSceneTools?.();
      return;
    }
    if(!sending)return;
    if(message.parts){
      if(pendingWrap){
        const owner=message.parts.find(part=>part.id===pendingWrap.owner);
        const step=owner?.features?.[pendingWrap.index];
        if(owner?.featureTip===pendingWrap.index && step?.operation==='tangentPlane' && step.attachment)
          pendingWrap.revision=sourceRevision(owner);
        else pendingWrap=null;
      }
      clearDraft();
    }else if(message.plateIdle || (message.done && ['cad_extrude','cad_linear_pattern','cad_circular_pattern','remove_feature','edit_edge_feature'].includes(message.job))){
      pendingWrap=null;
      sending=false;
    }
    else return;
    window.syncSceneTools?.();
  });
  function draftContext(){
    if(!draft)return '';
    const owner=parts.find(part=>part.id===draft.owner)?.name;
    if(draft.index!==null)return ['Шаг '+(draft.index+1),owner].filter(Boolean).join(' · ');
    if(stage==='sketch')return ['Черновик',planeLabel({plane:fields.plane.value,planeFeature:draft.planeFeature}),
      draft.frame ? owner : ''].filter(Boolean).join(' · ');
    if(stage==='extrusion' && fields.operation.value==='new')return 'Новая деталь · '+fields.plane.value;
    return ['Черновик',owner].filter(Boolean).join(' · ');
  }
  return {sync,featureTitle,draftContext,startWrap,get wraps(){return !!draft?.wrap;}};
}
