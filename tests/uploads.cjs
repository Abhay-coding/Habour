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
  let unreadable=false, stuck=false, run, registered=false, wifi=false, charging=false, uploads=0, offset=0, reads=0, there=0;
  const saved=new Map();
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
      getAssetsAsync:()=>({assets:[{id:"1",modificationTime:5,creationTime:1700000000000,filename:"photo.jpg",uri:"file:///photo.jpg"}]}),
      getAssetInfoAsync:async()=>{if(unreadable)throw Error(unreadable);return {};}
    },
    "expo":{requireOptionalNativeModule:name=>{if(name==="HarborLink")return null;assert.equal(name,"HarborClock");return {wait:async()=>{if(!stuck)await new Promise(()=>{});}};}},
    "expo/fetch":{fetch:(...args)=>send(...args)},
    "expo-file-system/legacy":{
      EncodingType:{Base64:"base64"},documentDirectory:"file:///",
      writeAsStringAsync:(name,text)=>{saved.set(name,text);},deleteAsync:name=>{saved.delete(name);},
      getInfoAsync:()=>{reads++;return {exists:true,size:524289,md5:"a".repeat(32)};},
      readAsStringAsync:(name,options)=>{if(name==="file:///saved-server1.json")return saved.get(name)||"";assert.equal(options.position,offset);return "AQ==";}
    }
  };
  // No timers and no global fetch: both stand still when the app has no screen.
  const context=vm.createContext({AbortController,require:name=>{assert.equal(name,"./route");return require("../mobile/route");}});
  const send=async(url,opts)=>{
    if(stuck)return new Promise((_,fail)=>opts.signal.addEventListener("abort",()=>fail(Error("aborted"))));
    if(url==="https://example.invalid/api/v1/photos")return {ok:true,json:()=>({total:there})};
    assert.equal(url,"https://example.invalid/api/v1/camera");
    const body=JSON.parse(opts.body);
    assert.equal(body.taken,1700000000);
    if(body.chunk){
      assert.equal(body.offset,offset);
      uploads++;
      offset+=Math.min(524288,body.size-offset);
      if(uploads===1)wifi=false;
    }
    return {ok:true,json:()=>({offset,complete:offset===body.size})};
  };
  const code=fs.readFileSync(path.join(__dirname,"../mobile/uploads.js"),"utf8");
  const task=new vm.SourceTextModule(code,{context});
  await task.link(name=>name.startsWith("./")
    ?new vm.SourceTextModule(fs.readFileSync(path.join(__dirname,"../mobile/"+name.slice(2)+".js"),"utf8"),{context})
    :new vm.SyntheticModule(Object.keys(native[name]),function(){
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
  // A saved photo is not read again, until the server has lost it.
  there=1;reads=0;
  assert.equal(await run(),1);
  assert.equal(reads,0);
  assert.equal(store.get("progress.server1"),"1 uploads verified · 0 skipped");
  there=0;
  await run();
  assert.equal(reads,1);
  stuck=true;
  assert.equal(await run(),2);
  assert.match(store.get("progress.server1"),/^Upload interrupted/);
  stuck=false;
  unreadable="broken photo";
  assert.equal(await run(),1);
  assert.equal(store.get("progress.server1"),"0 uploads verified · 1 skipped");
  unreadable="missing ACCESS_MEDIA_LOCATION permission";
  assert.equal(await run(),2);
  assert.match(store.get("progress.server1"),/^Upload interrupted/);
  unreadable=false;
  policy.enabled=false;
  update();
  await task.namespace.schedule();
  assert(!registered);
  console.log("Background policy, interruption, resume and duplicate checks passed");
}
test().catch(error=>{console.error(error);process.exitCode=1;});
