const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { loadSrc } = require('./_ts_loader.cjs')
const load = name => loadSrc('pages/Production/' + name)

const m = load('taskSelection')
const task = name => ({ id: name, name, order: 0, step_tokens: [name], known_tasks: [] })
const fixture = () => ({version: 1, sequences: [{id:'seq',name:'0010',order:0,steps:[task('anim'),task('light')],assets:[]}], assets:[{id:'asset',name:'hero',type:'char',order:0,group_id:null,steps:[task('anim')],assets:[],step_details:{anim:{notes:'Asset',status:'WIP'}}}], asset_groups:[], shots: [0,1,2].map(n=>({id:'sh'+n,name:'SHOT'+n,seq_id:'seq',order:n,inherit_steps:true,steps:[],assets:[],step_details:{anim:{status:'WIP',notes:'Keep',assignee:'OLD'},light:{status:'TODO'}}}))})
const targets = s => s.shots.flatMap(entity=>['anim','light'].map(departmentId=>({entity,task:task(departmentId),departmentId,statuses:['TODO','WIP','APPROVED']})))
const key = (s,row,col) => m.taskSelectionKey(targets(s)[row*2+col])

test('Ctrl toggles individual tasks, with stable logical keys after task materialization',()=>{
 const s=fixture(), t=targets(s)
 let selection=m.selectProductionTask(m.emptyTaskSelection(),t,key(s,0,0),true,false)
 selection=m.selectProductionTask(selection,t,key(s,2,1),true,false)
 assert.deepEqual(selection.keys,[key(s,0,0),key(s,2,1)])
 selection=m.selectProductionTask(selection,t,key(s,0,0),true,false)
 assert.deepEqual(selection.keys,[key(s,2,1)])
 assert.equal(m.taskSelectionKey({...t[0],task:{...t[0].task,id:'materialized'}}),key(s,0,0))
})
test('Shift selects the same department across rows; diagonal range selects a rectangle',()=>{
 const s=fixture(), t=targets(s)
 const start=m.selectProductionTask(m.emptyTaskSelection(),t,key(s,0,0),false,false)
 assert.deepEqual(m.selectProductionTask(start,t,key(s,2,0),false,true).keys,[key(s,0,0),key(s,1,0),key(s,2,0)])
 assert.deepEqual(m.selectProductionTask(start,t,key(s,1,1),false,true).keys,t.slice(0,4).map(m.taskSelectionKey))
 const reverse=m.selectProductionTask(m.emptyTaskSelection(),t,key(s,2,1),false,false)
 assert.equal(m.selectProductionTask(reverse,t,key(s,0,0),false,true).keys.length,6)
})
test('Ctrl+Shift extends selection, and filtered/collapsed tasks lose selection and anchor',()=>{
 const s=fixture(), t=targets(s)
 let selection=m.selectProductionTask(m.emptyTaskSelection(),t,key(s,2,1),false,false)
 selection=m.selectProductionTask(selection,t,key(s,0,0),true,false)
 selection=m.selectProductionTask(selection,t,key(s,1,0),true,true)
 assert.deepEqual(selection.keys,[key(s,2,1),key(s,0,0),key(s,1,0)])
 const visible=[key(s,2,1)]
 assert.deepEqual(m.pruneTaskSelection(selection,visible),{keys:visible,anchor:null})
 assert.equal(m.pruneTaskSelection(selection,t.map(m.taskSelectionKey)),selection)
 assert.deepEqual(m.selectProductionTask(selection,t.slice(2),key(s,1,1),false,true),{keys:[key(s,1,1)],anchor:key(s,1,1)})
})
test('batch assignment preserves review fields and templates, including locked shots and assets',()=>{
 const s=fixture(); s.shots[1].locked={by:'ME',at:'now'}
 const t=[...targets(s).filter(x=>x.task.name==='anim'),{entity:s.assets[0],task:task('anim')}]
 const original=JSON.stringify(s), next=m.applyTaskSelection(s,t,{kind:'artist',value:'TOM'})
 assert.equal(next.shots[0].step_details.anim.notes,'Keep')
 assert.equal(next.shots[0].step_details.anim.status,'WIP')
 assert.equal(next.assets[0].step_details.anim.assignee,'TOM')
 assert.equal(next.shots[1].steps.length,0)
 assert.equal(next.shots[1].step_details.anim.assignee,'TOM')
 assert.equal(next.sequences[0].step_details,undefined)
 assert.equal(JSON.stringify(s),original)
 const removed=m.applyTaskSelection(next,t,{kind:'artist',value:''})
 assert.equal(removed.shots[2].step_details.anim.assignee,'')
})
test('batch status respects department options and clearing badges retains notes and artists',()=>{
 const s=fixture(), t=targets(s)
 t[1].statuses=['TODO']
 const next=m.applyTaskSelection(s,t,{kind:'status',value:'APPROVED'})
 assert.equal(next.shots[0].step_details.light.status,'TODO')
 assert.equal(next.shots[2].step_details.anim.status,'APPROVED')
 const cleared=m.applyTaskSelection(next,t,{kind:'clear'})
 assert.equal(cleared.shots[0].step_details.anim.status,'')
 assert.equal(cleared.shots[0].step_details.anim.notes,'Keep')
 assert.equal(cleared.shots[0].step_details.anim.assignee,'OLD')
})
test('optional empty cells are selectable and missing entities are never resurrected',()=>{
 const s=fixture(), dep={id:'fx',name:'fx',step_tokens:['fx'],fixed:false,statuses:['TODO'],depends_on:[],scope:'shot',active:true}
 const tasks=m.trackingCellTasks(s,s.shots[0],dep,false,'ME')
 assert.equal(tasks[0].name,'fx')
 assert.equal(m.trackingCellTasks(s,s.shots[0],dep,true,'ME').length,0)
 const next=m.applyTaskSelection(s,[{entity:s.shots[0],task:tasks[0]}],{kind:'status',value:'TODO'})
 assert.equal(next.shots[0].step_details.fx.status,'TODO')
 const missing={...s,shots:[]}
 assert.equal(m.applyTaskSelection(missing,targets(s),{kind:'artist',value:'TOM'}),missing)
})

test('Mine gaps preserve physical department order for Shift rectangles',()=>{
 const s=fixture()
 const t=[{entity:s.shots[0],task:task('fx'),departmentId:'fx',columnOrder:2},
 {entity:s.shots[1],task:task('anim'),departmentId:'anim',columnOrder:0},
 {entity:s.shots[1],task:task('light'),departmentId:'light',columnOrder:1},
 {entity:s.shots[2],task:task('light'),departmentId:'light',columnOrder:1}]
 const start=m.selectProductionTask(m.emptyTaskSelection(),t,m.taskSelectionKey(t[0]),false,false)
 assert.deepEqual(m.selectProductionTask(start,t,m.taskSelectionKey(t[3]),false,true).keys,[t[0],t[2],t[3]].map(m.taskSelectionKey))
})
