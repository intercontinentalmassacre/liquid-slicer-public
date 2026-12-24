const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const solve=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/sketch-constraints.js'),'utf8')+'\nsketchSolveConstraints');
const square={kind:'path',points:[[0,0],[4,2],[4,5],[0,5]],bulges:[0,0,0,0]};
const circle={kind:'circle',center:[2,2],radius:1};
const base=[
  {kind:'horizontal',contour:0,vertex:0},
  {kind:'distanceU',contour:0,vertex:0,value:7},
  {kind:'vertical',contour:0,vertex:1},
  {kind:'fixed',contour:1,vertex:0,value:[2,2]}
];
function same(actual,expected){assert.deepEqual(JSON.parse(JSON.stringify(actual)),expected);}
const adjusted=solve([square,circle],base,{contour:0,vertex:1,point:[10,3]}).curves;
same(adjusted[0].points,[[3,3],[10,3],[10,5],[0,5]]);
same(square.points,[[0,0],[4,2],[4,5],[0,5]]);
same(solve(adjusted,base,{contour:1,vertex:0,point:[8,8]}).curves[1].center,[2,2]);
const fixed=i=>({kind:'fixed',contour:0,vertex:i,value:square.points[i]});
assert.ok(solve([square,circle],[...base,fixed(0),fixed(1)]).error);
const edges=[0,1,2,3].map(vertex=>({kind:'distanceU',contour:0,vertex,value:1}));
assert.ok(solve([square],edges).error);

const angleGeometry=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/sketch-constraints.js'),'utf8')+'\nsketchAngleGeometry');
const path={kind:'path',points:[[0,0],[4,0],[4,4],[0,4]],bulges:[0,0,0,0]};
const ray=(vertex,contour=0)=>({contour,vertex});
const angle={kind:'angle',...ray(0),otherContour:0,otherVertex:1,value:60,side:-1};
same(angleGeometry([path],ray(0),ray(1)),{a:[4,0],b:[0,0],c:[4,0],d:[4,4],value:90,side:-1});
same(angleGeometry([path],ray(3),ray(0)),{a:[0,0],b:[0,4],c:[0,0],d:[4,0],value:90,side:-1});
const measured=(curves)=>angleGeometry(curves,ray(0),ray(1));
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8, a+' != '+b);
const turned=solve([path],[angle]).curves;
same(turned[0].points.slice(0,2),path.points.slice(0,2));
close(measured(turned).value,60);
assert.equal(measured(turned).side,-1);
close(Math.hypot(turned[0].points[2][0]-4,turned[0].points[2][1]),4);
const withHeight=solve([path],[{kind:'horizontal',...ray(0)},{kind:'distanceV',...ray(1),value:4},angle]).curves;
close(measured(withHeight).value,60);
close(withHeight[0].points[2][1],4);
assert.ok(solve([path],[angle,...[0,1,2].map(vertex=>({kind:'fixed',...ray(vertex),value:path.points[vertex]}))]).error);
assert.ok(solve([path],[angle,{...angle,vertex:1,otherVertex:0,side:1}]).error);
assert.equal(angleGeometry([path],ray(0),ray(0)),null);
assert.equal(angleGeometry([{...path,bulges:[0,.5,0,0]}],ray(0),ray(1)),null);
const detached={...path,points:[[4,0],[6,0],[6,-4],[4,-4]]};
// Equal coordinates in different contours are not a shared topological vertex.
same(angleGeometry([path,detached],ray(0),ray(0,1)),{a:[0,0],b:[4,0],c:[4,0],d:[6,0],value:0,side:1});
const separate=solve([path,detached],[{...angle,otherContour:1,otherVertex:0}]).curves;
close(angleGeometry(separate,ray(0),ray(0,1)).value,60);
const secondAngle={...angle,otherVertex:2,value:150,side:1};
const together=solve([path],[{kind:'fixed',...ray(0),value:[0,0]},{kind:'fixed',...ray(1),value:[4,0]},secondAngle,angle]).curves;
same(together[0].points.slice(0,2),path.points.slice(0,2));
close(angleGeometry(together,ray(0),ray(1)).value,60);
close(angleGeometry(together,ray(0),ray(2)).value,150);

const pointDistance={kind:'pointDistance',...ray(0),otherContour:1,otherVertex:0,value:5};
const arc={...path,bulges:[.25,0,0,0]};
const crossContour=solve([arc,circle],[fixed(0),pointDistance]).curves;
same(crossContour[0],arc);
close(Math.hypot(...crossContour[1].center),5);
assert.equal(crossContour[1].radius,circle.radius);
same(circle.center,[2,2]);
const anchored=solve([arc,circle],[pointDistance],{...ray(0,1),point:[3,4]}).curves;
same(anchored[1].center,[3,4]);
close(Math.hypot(anchored[0].points[0][0]-3,anchored[0].points[0][1]-4),5);

const leg={...pointDistance,...ray(1),otherContour:0,otherVertex:2,value:6};
const solvedLeg=solve([path],[{kind:'fixed',...ray(1),value:[4,0]},angle,leg]).curves;
close(measured(solvedLeg).value,60);
close(Math.hypot(solvedLeg[0].points[2][0]-4,solvedLeg[0].points[2][1]),6);
const axis={kind:'distanceU',...ray(0),value:4};
const adjacent={...pointDistance,otherContour:0,otherVertex:1};
const p=solve([path],[axis,adjacent]).curves[0].points;
same(p.slice(0,2),[[0,0],[4,3]]);
assert.ok(solve([path],[axis,{...adjacent,value:3}]).error);
assert.ok(solve([path,circle],[fixed(0),base[3],pointDistance]).error);
assert.ok(solve([path,circle],[pointDistance,{...pointDistance,contour:1,otherContour:0}]).error);
for(const invalid of [{...pointDistance,otherVertex:1},{...pointDistance,otherContour:0},
                      {...pointDistance,value:0},{...pointDistance,value:Infinity}]){
  assert.ok(solve([path,circle],[invalid]).error);
}

const from=(contour,otherContour,value)=>({kind:'pointDistance',...ray(0,contour),otherContour,otherVertex:0,value});
const centers=[[0,0],[6,0],[2,0]].map(center=>({...circle,center}));
const fixedCenter=contour=>({kind:'fixed',...ray(0,contour),value:centers[contour].center});
const collinear=solve(centers,[fixedCenter(0),fixedCenter(1),from(0,2,5),from(1,2,5)]).curves;
same(collinear.map(curve=>curve.center),[[0,0],[6,0],[3,4]]);
const triangle=solve([path],[{...adjacent,value:5},{...leg,value:6},{...adjacent,otherVertex:2,value:7}]).curves[0].points;
for(const [a,b,length] of [[0,1,5],[1,2,6],[0,2,7]]){
  assert.ok(Math.abs(Math.hypot(triangle[a][0]-triangle[b][0],triangle[a][1]-triangle[b][1])-length)<1e-7);
}
