const test=require('node:test'),assert=require('node:assert/strict'),r=require('../eagle/regional.js');
test('Los Angeles DST spring/fall, cross-zone dates independent of browser',()=>{
 r.configure({timezone:'America/Los_Angeles',locale:'en-US',date_format:'ymd',time_format:'24h'});
 let [a,b]=r.dayBounds('2026-03-08');assert.equal(new Date(a*1000).toISOString(),'2026-03-08T08:00:00.000Z');assert.equal(b-a,23*3600);
 [a,b]=r.dayBounds('2026-11-01');assert.equal(b-a,25*3600);
 assert.equal(r.day(Date.parse('2026-03-08T07:50:00Z')),'2026-03-07');assert.equal(r.shift('2026-03-08',1),'2026-03-09');
 assert.equal(r.formatDate(Date.parse('2026-03-08T07:50:00Z')),'2026-03-07');assert.equal(r.formatTime(Date.parse('2026-03-08T07:50:00Z')),'23:50:00');
});
test('half-hour offset, China, locale date formatting, invalid date',()=>{
 r.configure({timezone:'Asia/Kolkata',date_format:'dmy',time_format:'12h'});
 const [a,b]=r.dayBounds('2026-12-22');assert.equal(new Date(a*1000).toISOString(),'2026-12-21T18:30:00.000Z');assert.equal(b-a,86400);
 assert.equal(r.formatDate(a*1000),'22/12/2026');assert.match(r.formatTime(a*1000),/12:00:00/);
 r.configure({timezone:'Asia/Shanghai'});assert.equal(r.day(Date.parse('2026-12-21T16:00:00Z')),'2026-12-22');
 assert.ok(Number.isNaN(r.dayBounds('2026-02-30')[0]));
});
