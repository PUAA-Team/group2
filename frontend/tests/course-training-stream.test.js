import test from "node:test";
import assert from "node:assert/strict";
import { mergeTrainingEvents, openTrainingStream } from "../live/training-stream.js";

test("websocket uses same host, resumes using delivered cursor, merges batches and stops after terminal", () => {
  const sockets = [];
  const pending = [];
  const states = [];
  let rows = [{seq:1}];
  const dispose = openTrainingStream({origin:"https://training.test:5489",workspaceId:"ws",jobId:"job",
    open(url) { const channel={url,close(){ this.closed=true; }}; sockets.push(channel); return channel; },
    getCursor:()=>rows.at(-1)?.seq || 0, onOnline: state=>states.push(state),
    onFrame: frame=>{rows=mergeTrainingEvents(rows,frame.events);},
    later(func,delay){pending.push([func,delay]);return pending.length;},stopTimer(){}});
  assert.equal(String(sockets[0].url),"wss://training.test:5489/api/v1/workspaces/ws/jobs/job/monitor?after=1");
  sockets[0].onmessage({data:JSON.stringify({type:"training", status:"running",revision:2,events:[{seq:2}]})});
  sockets[0].onclose({code:1006});
  assert.equal(pending[0][1],1000);
  pending.shift()[0]();
  assert.equal(sockets[1].url.searchParams.get("after"),"2");
  sockets[1].onmessage({data:JSON.stringify({type:"training",status:"succeeded",revision:3,events:[{seq:2},{seq:3}]})});
  sockets[1].onclose({code:1000});
  assert.deepEqual(rows.map(row=>row.seq),[1,2,3]);
  assert.deepEqual(states,[true,false,true,false]);
  assert.equal(pending.length,0);
  dispose();
  assert.equal(sockets[1].closed,true);
});
