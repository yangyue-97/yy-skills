# 常用片段

直接 `python -X utf8 $WL eval --file xxx.js --expect-doc "<文档名>"`（可加 `--out evidence.json` 落盘结构化结果），或 `--code` 内联。

## 读文档概况

```js
var d = Application.ActiveDocument;
return {
  name: d.Name,
  path: d.FullName,
  paragraphs: d.Paragraphs.Count,
  sections: d.Sections.Count,
  fields: d.Fields.Count,
  shapes: d.Shapes.Count
};
```

## 遍历段落（缓存集合属性）

```js
var d = Application.ActiveDocument;
var n = d.Paragraphs.Count;
var out = [];
for (var i = 1; i <= n; i++) {
  var p = d.Paragraphs.Item(i);
  out.push({ i: i, style: p.Style.NameLocal, text: p.Range.Text.slice(0, 40) });
}
return out.slice(0, 50);
```

## 批量替换格式（kwpsapiex，需注入）

```js
return findAndReplaceFormat({
  findText: "旧",
  replaceFont: { Bold: true, Color: 0x00B050 }
});
```

## 读取页眉/页脚结构

```js
var d = Application.ActiveDocument;
var sec = d.Sections.Item(1);
var out = {};
for (var t = 1; t <= 3; t++) {
  var hf = sec.Footers.Item(t);
  out["footer" + t] = {
    linked: hf.LinkToPrevious,
    text: hf.Range.Text,
    fields: hf.Range.Fields.Count,
    shapes: hf.Range.ShapeRange.Count
  };
}
return out;
```

## 插入页码（kwpsapiex）

```js
return insertPageNumber({
  sectionBegin: 1, sectionEnd: 1,
  target: "footer", alignment: 1,
  format: "第 {PAGE} 页 共 {NUMPAGES} 页"
});
```

## 保存与另存

```js
var d = Application.ActiveDocument;
d.Save();
return d.FullName;
```

```js
var d = Application.ActiveDocument;
d.SaveAs2("D:\\tmp\\out.docx");
return d.FullName;
```

## 安全批量修改的写法

```js
var d = Application.ActiveDocument;
var n = d.Paragraphs.Count;
var targets = [];
for (var i = 1; i <= n; i++) {
  var p = d.Paragraphs.Item(i);
  if (p.Range.Text.indexOf("关键词") >= 0) targets.push(i);
}
// 先预览，确认后再改
return { count: targets.length, sample: targets.slice(0, 10) };
```

## 诊断：某个属性到底存不存在

```js
var d = Application.ActiveDocument;
return {
  hasPageNumbers: typeof d.Sections.Item(1).PageNumbers !== "undefined",
  footers: d.Sections.Item(1).Footers.Count,
  firstFooterType: d.Sections.Item(1).Footers.Item(1).Type
};
```
