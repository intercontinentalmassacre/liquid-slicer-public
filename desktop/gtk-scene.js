// Capture the material and buffer bindings for each mesh pass. Both backends
// use createGpu's face ordering, shader sources and selection/depth passes.
function gtkSceneBackend(channel) {
  const send=message=>channel.postMessage(JSON.stringify(message));
  let nextBuffer=0, frame=null;
  const bound={}, attributes={}, uniforms={};
  let depth=0x0201, blend=false, writeColor=true;
  function upload(id,size,offset,values){
    if(size!==null)send({buffer:id,size});
    if(!values)return;
    const bytes=new Uint8Array(values.buffer,values.byteOffset,values.byteLength);
    // Bound the IPC message size even for multi-million-triangle imports.
    for(let i=0;i<bytes.length;i+=196608){
      const chunk=bytes.subarray(i,i+196608);
      let encoded;
      if(chunk.toBase64)encoded=chunk.toBase64();
      else{
        const groups=[];
        for(let j=0;j<chunk.length;j+=8192)groups.push(String.fromCharCode(...chunk.subarray(j,j+8192)));
        encoded=btoa(groups.join(''));
      }
      send({buffer:id,offset:offset+i,bytes:encoded});
    }
  }
  function draw(mode,first,count,indexed){
    if(count)frame.draws.push({mode,first,count,indexed,indices:bound[0x8893],
      attributes:{...attributes},uniforms:{...uniforms},depth,blend,writeColor});
  }
  return {
    gtk:true, FLOAT:0x1406,SHORT:0x1402,TRIANGLES:4,POINTS:0,
    ARRAY_BUFFER:0x8892,ELEMENT_ARRAY_BUFFER:0x8893,BLEND:0x0be2,
    LESS:0x0201,EQUAL:0x0202,LEQUAL:0x0203,
    program(vertex,fragment){send({shaders:[vertex,fragment]});},
    getAttribLocation:(_,name)=>name,getUniformLocation:(_,name)=>name,
    createBuffer:()=>++nextBuffer,bindBuffer(target,id){bound[target]=id;},
    bufferData(target,values){
      if(frame && ArrayBuffer.isView(values)){
        // Contact and drain markers may reuse the same buffer twice in a frame.
        frame.draws.push({markers:bound[target],values:Array.from(values)});
      }else upload(bound[target],values.byteLength??values,0,ArrayBuffer.isView(values)?values:null);
    },
    bufferSubData(target,offset,values){upload(bound[target],null,offset,values);},
    vertexAttribPointer(name,_,type,normalized){attributes[name]={id:bound[this.ARRAY_BUFFER],type,normalized};},
    enableVertexAttribArray(){}, disableVertexAttribArray(name){delete attributes[name];},
    vertexAttrib3f(name,x,y,z){attributes[name]=[x,y,z];},
    uniformMatrix3fv(name,_,values){uniforms[name]=values;}, uniform3fv(name,values){uniforms[name]=values;},
    uniform3f(name,x,y,z){uniforms[name]=[x,y,z];},uniform1i(name,v){uniforms[name]=v;},uniform1f(name,v){uniforms[name]=v;},
    enable(cap){if(cap===this.BLEND)blend=true;},disable(cap){if(cap===this.BLEND)blend=false;},
    depthFunc(v){depth=v;},colorMask(v){writeColor=v;},
    drawArrays(mode,first,count){draw(mode,first,count,false);},
    drawElements(mode,count,_,offset){draw(mode,offset/4,count,true);},
    begin(bed,r,empty){
      frame={bed,empty,cssWidth:innerWidth,rect:[r.left/innerWidth,r.top/innerHeight,r.width/innerWidth,r.height/innerHeight],draws:[]};
    },
    shadow(map){upload(0,map.alpha.byteLength,0,map.alpha);},
    present(){send({frame});frame=null;},
  };
}
