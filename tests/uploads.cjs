// Run with node --experimental-vm-modules tests/uploads.cjs
// Exercise the shipped JS task with fake native devices and no network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function test() {
  const store = new Map([
    ["hosts", JSON.stringify([{ id: "server1", url: "https://example.invalid" }])],
    ["server1", "test-only"]
  ]);
  const policy = {enabled:true,background:true,wifi:true,charging:true};
  const update = () => store.set("camera.server1",JSON.stringify(policy));
  update();
  let run, registered=false, wifi=false, charging=false, uploads=0, offset=0;
  const native = {
    "expo-secure-store": {
      getItemAsync:key=>store.get(key), setItemAsync:(k,v)=>store.set(k,v),
      deleteItemAsync:k=>store.delete(k)
    },
    "expo-background-task": {
      BackgroundTaskResult:{Success:1,Failed:2},
      registerTaskAsync:()=>{registered=true;},
      unregisterTaskAsync:()=>{registered=false;}
    },
    "expo-task-manager": {
      defineTask:(name,handler)=>{run=handler;},
      isTaskRegisteredAsync:()=>registered
    },
    "react-native":{AppState:{currentState:"background"}},
    "expo-battery":{BatteryState:{CHARGING:1,FULL:2}, getBatteryStateAsync:()=>Number(charging)},
    "expo-network":{NetworkStateType:{WIFI:"wifi"}, getNetworkStateAsync:()=>({type:wifi?"wifi":"cellular"})},
    "expo-media-library":{
      getPermissionsAsync:()=>({granted:true}),
      getAssetsAsync:()=>({assets:[{filename:"photo.jpg",uri:"file:///photo.jpg"}]}),
      getAssetInfoAsync:()=>({})
    },
    "expo-file-system/legacy":{
      EncodingType:{Base64:"base64"},
      getInfoAsync:()=>({exists:true,size:524289,md5:"a".repeat(32)}),
      readAsStringAsync:(_,options)=>{assert.equal(options.position,offset);return "AQ==";}
    }
  };
  const context=vm.createContext({fetch:async(url,opts)=>{
    assert.equal(url,"https://example.invalid/api/v1/camera");
    const body=JSON.parse(opts.body);
    if(body.chunk){
      assert.equal(body.offset,offset);
      uploads++;
      offset+=Math.min(524288,body.size-offset);
      if(uploads===1)wifi=false;
    }
    return {ok:true,json:()=>({offset,complete:offset===body.size})};
  }});
  const code=fs.readFileSync(path.join(__dirname,"../mobile/uploads.js"),"utf8");
  const task=new vm.SourceTextModule(code,{context});
  await task.link(name=>new vm.SyntheticModule(Object.keys(native[name]),function(){
    for(const [key,value] of Object.entries(native[name]))this.setExport(key,value);
  },{context}));
  await task.evaluate();
  await task.namespace.schedule();
  assert(registered);
  await run();
  assert.equal(store.get("progress.server1"),"Waiting for Wi-Fi");
  wifi=true;
  await run();
  assert.equal(store.get("progress.server1"),"Waiting for charging");
  assert.equal(uploads,0);
  charging=true;
  await run();
  assert.equal(offset,524288);
  wifi=true;
  await run();
  await run();
  assert.equal(uploads,2);
  assert.equal(offset,524289);
  policy.enabled=false;
  update();
  await task.namespace.schedule();
  assert(!registered);
  console.log("Background policy, interruption, resume and duplicate checks passed");
}
test().catch(error=>{console.error(error);process.exitCode=1;});
