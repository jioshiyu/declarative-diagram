'use strict';
// 由 diagram_kit/elk.py 调用的最小 ELK 桥：读 JSON、布局、写 JSON。
// 不解析 stdin/不打印图；stdout 只留给错误，Python 用临时文件承接。
const fs = require('fs');
const ELK = require(process.env.DDIAG_ELKJS || process.env.WB_ELKJS || 'elkjs');

const inPath = process.argv[2];
const outPath = process.argv[3];
if (!inPath || !outPath) {
  console.error('usage: node elk_runner.js <in.json> <out.json>');
  process.exit(2);
}

const graph = JSON.parse(fs.readFileSync(inPath, 'utf8'));
const elk = new ELK();
elk.layout(graph).then((out) => {
  fs.writeFileSync(outPath, JSON.stringify(out));
}).catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
