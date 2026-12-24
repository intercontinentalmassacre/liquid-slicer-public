const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('../desktop/settings.js'), 'utf8');
const start = source.indexOf('let projectPrint=');
const end = source.indexOf("get('resins').onclick", start);
assert.ok(start >= 0 && end > start);

const fields = {
  machine: {value:'mars'}, prints: {value:'Точная'}, layer: {valueAsNumber:.075},
  mode: {value:'manual'}, printName: {value:'Черновик', focus(){}}
};
const saved = {model:'mars', name:'Точная', layer:.035, mode:'auto'};
const project = {...saved, layer:.09, mode:'none'};
const calls = [];
let message;
const context = vm.createContext({
  focusPrepareField:field=>field.focus(), get: id=>fields[id], db: {prints:[saved, {...saved,model:'saturn'}]}, project,
  post: m=>{message=m;}, selectDesktopPreset: kind=>calls.push(kind),
  applyDesktopPreset: (kind,row)=>calls.push(row), summaries(){}, dirty(){}, showProfile(){}
});
vm.runInContext(source.slice(start,end)+'\nprojectPrint=project;usingProjectPrint=true;',context);
fields.prints.onclick();
assert.equal(message.profiles.length,2);
assert.equal(message.profiles.filter(p=>p.current).length,1);
assert.equal(message.profiles[0].detail,'Слой 0,075 мм · Ручные точки');
assert.equal(message.profiles[1].detail,'Слой 0,035 мм · Автоопоры');

const choose = choice=>context.applyPickedPrint({model:'mars',name:saved.name,project:false,...choice});
choose({project:true});              // Keep unsaved values on reselection.
choose({model:'saturn'});            // Ignore a reply for a previous printer.
choose({name:'Удалённый профиль'});
assert.deepEqual(calls,[]);
choose({});
choose({project:true});
assert.deepEqual(calls,['prints',project]);
