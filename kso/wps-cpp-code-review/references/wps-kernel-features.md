# wps内核特性详细说明
本文件为 SKILL.md 中[wps内核特性]模块提供好/坏代码对比。
[wps内核特性]中所有子项皆标记为[CRITICAL]

# 详细规则
## 1. COM 对象管理

### ks_comptr attach/detach

项目 COM 智能指针封装于 `foundation_bundle/include/kbase/com/ksmartptr.h`。

- `attach(p)` 接管裸指针所有权（**不 AddRef**），传入的指针必须已持有一次引用
- `detach()` 放弃所有权返回裸指针（**不 Release**），调用方负责后续 Release
- 赋值/构造从裸指针会**自动 AddRef**，与 `attach` 语义不同，不可混淆
- `operator&()` 断言内部指针为 null，对非空 comptr 取地址会触发 ASSERT
- `KS_ASSIGN`/`RELEASE`/`KS_RELEASE` 宏针对裸指针，不可与 `ks_comptr` 混用
- `ks_bstr` 的 `attach`/`detach` 同理
- `AddRef`/`Release` 必须配对

### KS_NEW / RTS_NEW / DL_NEW

定义于 `foundation_bundle/include/kbase/kcomobj.h`。

- `KS_NEW(T)` 返回裸指针，构造函数设 `_nRef = 1`
- **错误**: `ks_comptr<T> ptr = KS_NEW(T)` — 赋值 AddRef 使 `_nRef = 2`，泄漏
- **正确**: `ks_comptr<T> ptr; ptr.attach(KS_NEW(T));`
- `RTS_NEW`/`DL_NEW` 同理，初始 refcount=1，必须用 attach 接管
- 通过接口返回 COM 对象时，必须使用二级指针 `IFoo** ppOut` + `CreateInstance(Q** ppv)` 模式

## 2. ExecToken 指针体系

定义于 `core_bundle/include/alg/algo.h` 和 `core_bundle/include/alg/exec/alg_token_assist.h`。

三种指针语义：

| 类型 | 语义 | 所有权 |
|------|------|--------|
| `const_token_ptr` | 只读 | 无 |
| `mutable_token_ptr` | 可写 | 无 |
| `managed_token_ptr` | 可写 | 需管理生命周期 |

关键规则：

- `managed_token_ptr` **不是 RAII**，需手动 `DestroyExecToken` 或用 `managed_token_assist`/`_KExecToken` 包装
- `managed_token_assist` 禁止拷贝，析构自动销毁；所有权转移用 `detach()`/`pass()`
- 接口传递：只读用 `const_token_ptr`，修改用 `mutable_token_ptr`，输出新 token 用 `managed_token_ptr*`（二级指针）
- `managed_token_ptr` 右值隐式转换已 delete，防止返回值被忽略泄漏
- 不可将 `const_token_ptr` 隐式转为 `mutable_token_ptr`
- `managed_token_assist::set()` 先 clear 旧值再接管；直接对底层指针赋值会泄漏旧 token
- `compatible_token_holder` 取 `get_mutable()` 仅在 managed 模式下合法
- `_KExecToken::Attach` 先 Clear 旧值再接管，`Detach` 释放所有权，`Copy` 克隆

## 3. MSR 全局字符串池

实现于 `core_bundle/kfc/alg/service/msr.cpp`，声明于 `core_bundle/kfc/include/alg/msr.h`。

MSR 是全局共享的字符串 intern 池，`MSR_HANDLE`（`MSR_DATA2*`）含 `refer` 引用计数。

- `msrIdentifyStringResource` — 查找或创建，返回时已持有一次引用
- `msrReferStringResource` — 复制 handle 时须调用以增加引用
- `msrUnreferStringResource` — 减少引用，归零时从池中移除并释放
- `msrFindStringResource` — 查找但**不增加引用**，返回弱引用，多线程下可能悬空
- 常见错误：忘记 unrefer 致字符串池膨胀；多次 unrefer 致 use-after-free；复制 handle 未 refer 致悬空
- ExecToken 内嵌的 `MSR_HANDLE`（`ExecTokenSTR::msrValue`、`ExecTokenFXREF` 中多个字段）在 token 销毁时需正确 unrefer

## 4. 项目特定内存管理

- `AlgAlloc`/`AlgFree` 必须配对（对应 `AlgAlloc2`/`AlgFree2`）
- 缓冲区操作使用 `ks_memcpy_s`/`ks_memmove_s`，检查参数正确性
- `HRESULT` 返回值必须用 `SUCCEEDED`/`FAILED` 检查（详见编码规范 S9.3、S10.1）

## 5. 跨平台与工程规范

- 代码必须跨平台，平台相关代码必须包在平台宏内（`#ifdef X_OS_WINDOWS` / `X_OS_LINUX` / `X_OS_MAC`）
- 宽字符类型必须使用 `WCHAR`，禁止 `wchar_t` 或 `unsigned short`
- 禁止跨模块（DLL/SO 边界）`new`/`delete`

## 6. 接口 BSTR 参数传递
 接口中接受 `BSTR` 参数的方法时，禁止直接传入 `const wchar_t*`、`std::wstring`、`CString`、`WCHAR*` 等非 BSTR 类型的字符串，必须使用 `ks_bstr` 包装。
`BSTR` 是长度前缀字符串，内存布局与普通 `wchar_t*` 不同。直接传入普通字符串会导致 COM 层按 BSTR 格式读取长度前缀，引发内存越界读取或崩溃。

```cpp
// 错误：直接传入非 BSTR 类型
pFont->put_Name(fontFamily);           // fontFamily 为 const wchar_t* 或 std::wstring
pRange->put_Text(strValue.c_str());    // strValue 为 std::wstring
// 正确：使用 ks_bstr 包装
pFont->put_Name(ks_bstr(fontFamily));
pRange->put_Text(ks_bstr(strValue));
```

## 7. 禁止代码中显示使用wchar_t类型，可以使用WPS封装好的wchar_t类型
wchar_t类型在Windows和Unix-like系统上存在字节数差异，使用WPS封装好的wchar_t类型可以保证在不同平台上的兼容性。

## 8. ET 单元格 CellNode 访问前置检查

ET 表格数据层中，`GetCellFmlaType(hCell)` 返回 `FR_CELL_FMLA_NONE` 时，`GetCellNode(hCell)` 可能返回**已释放 CellNode 的残留野指针**（FmlaType 与 CellNode 是否存在不等价）。访问 `GetCellNode(hCell)` 前必须先确认 FmlaType 非 `FR_CELL_FMLA_NONE`，且对返回的 `CellNode*` 判空，两个条件缺一不可：

```cpp
// 错误：未检查 FmlaType 直接取 CellNode，可能解引用已释放的 CellNode（悬空指针/UAF）
if (CellNode* pNode = pSheetData->GetCellNode(hCell))
{
    ... // pNode->LeakFlags() 可能访问野指针
}

// 正确：先判断 FmlaType，再判断 CellNode
if (FR_CELL_FMLA_NONE != pSheetData->GetCellFmlaType(hCell))
{
    if (CellNode* pNode = pSheetData->GetCellNode(hCell))
    {
        pNode->...
    }
}
```

- 仅判空 `GetCellNode(hCell)` **不足以**保证安全：FmlaType 为 NONE 时返回值可能是未清理的残留指针，非空但悬空
- 顺序不可颠倒：FmlaType 检查必须在 `GetCellNode` 之前