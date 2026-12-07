# 散弹判空与容错补丁（NG）

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「散弹判空与容错补丁（NG）」。

入参处的防御性判空仍按 SKILL.md「误报防范原则」与 S3.4 **不报**。本节只处理「判空改变了同函数已有控制流、返回码或循环不变量」。报告时必须引用下列条款编号。同一处 `continue` 已报 **NG-C1** 时，不再用 **NG-W3** 打同一句。

## NG-C1 无第三表达式的 for 中 continue 跳过唯一推进

**[CRITICAL]**

`for (i; cond;)`（或等价 `while`）第三表达式为空时，退出靠体内 `++i` / `--n` / 删元素。`continue`（或不推进就跳回条件的 `goto`）若落在这些语句之前，该路径死循环。可兼引 S4.1，只开一条，禁止降成 WARNING，禁止再单独开一条 S4.1。

```cpp
// 错误：continue 不推进
for (INT i = 0; i < nCnt;) {
    if (!pRange)
        continue;
    RemoveAt(i);
    --nCnt;
}

// 正确：continue 前推进，或改 return/break
for (INT i = 0; i < nCnt;) {
    if (!pRange)
        return E_FAIL;
    RemoveAt(i);
    --nCnt;
}
```

**不是本条**：`return` / `break` 会离开循环；若跳过必做清理，改看 NG-W1～NG-W3 或错误处理，不得按死循环报。

对照：`KTableWidthHelper::_MoveTextWhenMerge`。

---

## NG-C2 判空早退插在同一指针的懒创建之前

**[CRITICAL]**

须同时成立：① 新增 `if (!p) return …`，或 `KS_CHECK_*` / `KSO_CHECK_RETURN` 等宏早退；② 同函数后文，或其后调用的补齐函数，对**同一指针**在为空时赋回（`Makesure`/`Ensure`/`Create`/`Init`/`new`）。补齐若不在本函数体内，必须读到被调函数里 `new`/赋值那一层。入口早退把「补齐后继续」改成「当失败返回」。

```cpp
// 错误：判空早退在懒创建之前
void UpdateCaret()
{
    if (!m_pCaretPos)
        return;
    MakesureCaret();  // !m_pCaretPos 时 new 赋回同一成员
    m_pCaretPos->Show();
}

// 正确：先补齐再使用
void UpdateCaret()
{
    MakesureCaret();
    if (!m_pCaretPos)
        return;
    m_pCaretPos->Show();
}
```

**不是本条**：后文出现无关的 `Create`/`new`。

对照：`KSelection::__UpdateCaret`（补齐在被调 `__MakesureCaret`）。

---

## NG-W1 早退挡住不依赖该指针的先返回分支

**[WARNING]**

函数里已有「不用该指针也会先 return」的分支。把判空插在该分支之前，会改掉该分支的返回值。

```cpp
// 错误：入口判空挡住后面不依赖该指针的 return TRUE
BOOL NeedScroll(int storyType, RenderSvr* pRenderSvr)
{
    if (!pRenderSvr)
        return FALSE;
    if (storyType != MainText)
        return TRUE;
    return pRenderSvr->NeedScroll();
}

// 正确：不依赖该指针的分支放在判空之前
BOOL NeedScroll(int storyType, RenderSvr* pRenderSvr)
{
    if (storyType != MainText)
        return TRUE;
    if (!pRenderSvr)
        return FALSE;
    return pRenderSvr->NeedScroll();
}
```

对照：`KWpsView::_NeedScrollView`。

---

## NG-W2 跳过语义被改成失败码

**[WARNING]**

同块对「不适用」本是成功跳过（`S_OK` / `S_FALSE` 等）。空指针被写成失败码（`E_FAIL` 等），从跳过变成整次操作失败。

```cpp
// 错误：空指针改成失败码
HRESULT DeleteInvisible()
{
    if (!IsOfficialView())
        return S_OK;
    if (!pActiveView)
        return E_FAIL;
    return pActiveView->DeleteInvisible();
}

// 正确：空指针与「不适用」一样成功跳过
HRESULT DeleteInvisible()
{
    if (!IsOfficialView() || !pActiveView)
        return S_OK;
    return pActiveView->DeleteInvisible();
}
```

对照：`officialtemplate::DeleteInvisibleContent`。

---

## NG-W3 continue 发生在循环产出已写入之后

**[WARNING]**

`continue` 跳过注销、删除或 `break`，但 range / 标志等产出在 `continue` 之前已赋值，循环结束后仍按该产出继续。同一 `continue` 已因不推进循环而命中 **NG-C1** 时，只报 C1，不叠加本条。

```cpp
// 错误：产出已写入后 continue，跳过注销/删除
for (INT i = 0; i < n; ++i) {
    rgBefore = pFunc->GetBefore();
    rgAfter = pFunc->GetAfter();
    if (!pRange)
        continue;
    UnRegister(pFunc);
    RemoveAt(i);
}

// 正确：先判定再写产出，或 continue 前不要留下半成品
for (INT i = 0; i < n; ++i) {
    if (!pRange)
        continue;
    rgBefore = pFunc->GetBefore();
    rgAfter = pFunc->GetAfter();
    UnRegister(pFunc);
    RemoveAt(i);
}
```

对照：`omath::SplitTextFunc`。

---

## NG-W4 判空 if 之后同字段只护一侧

**[WARNING]**

须同时成立：① 本次 diff 刚对某结构体字段判空；② 从该判空 `if` **语句之后**起，到离开当前 `for`/`if` 分支之前，解引用**同一字段、另一实例**。中间允许使用已判空的那一侧。按 S3.4 报 WARNING，禁止用「整单入参 S3.4 不报」吞掉。

```cpp
// 错误：rdPrev 判空后仍解引用 rd.pEndRange
if (nMgRow > 0) {
    if (!rdPrev.pEndRange)
        continue;
    gcpPrev = rdPrev.pEndRange->GetEnd();  // 同侧，不算
    gcp = rd.pEndRange->GetEnd();          // 另一实例，报
}

// 正确：另一实例一并判空
if (nMgRow > 0) {
    if (!rdPrev.pEndRange || !rd.pEndRange)
        continue;
    gcpPrev = rdPrev.pEndRange->GetEnd();
    gcp = rd.pEndRange->GetEnd();
}
```

- 判空 `if` 自己的 `continue`/`return` **不算**窗口终点。
- 不要扫到当前分支的 `else`、外层循环后半段、或函数其余所有同类指针。
- 不要用编译器 CFG「基本块」理解本条。

对照：`KTableWidthHelper::_MoveTextWhenMerge`（`rdPrev.pEndRange` / `rd.pEndRange`）。

---

## NG-S1 赋值被 if 包住后初值不是后续哨兵

**[SUGGESTION]**

`get_X(&val)` 外包 `if (ptr)` 后，`val` 的声明初值必须等于后续比较用的哨兵。初值为 `0`、判断却是 `val != wpsUndefined`（`9999999`）时，空指针会把「未知」当成合法值。

```cpp
// 错误：空指针时 fontSize 仍为 0，后续当成合法字号
int fontSize = 0;
if (spFont)
    spFont->get_Size(&fontSize);
if (fontSize != wpsUndefined)
    applySize(fontSize);

// 正确：初值等于后续哨兵
int fontSize = wpsUndefined;
if (spFont)
    spFont->get_Size(&fontSize);
if (fontSize != wpsUndefined)
    applySize(fontSize);
```

对照：`KParaLayout::__SetData`。
