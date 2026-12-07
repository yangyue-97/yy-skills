# CoreNotify 注册/反注册生命周期规范

本文件为 SKILL.md 中 [CoreNotify 生命周期] 模块提供审查条款。

## 背景

WPS 框架层的 `IKCoreNotify` / `IKCoreNotifyFilter`（声明于 `core_bundle/include/kso/framework/corenotify.h`）采用"注册—回调—反注册"模型，观察者通过 `RegisterNotify` / `RegisterNotifyFilter` 向 `IKCoreObject` 注册，通过 `UnRegisterNotify` / `UnRegisterNotifyFilter` 反注册。

历史上大量崩溃和内存泄漏源于：
- 注册后对象析构时漏反注册 → 悬空回调指针 → 崩溃
- 多窗口/多文档场景下对不同 `IKCoreObject` 分别注册，关闭部分窗口时遗漏反注册
- `IKCoreObject` 生命期短于观察者，`ksoNotify::ksoDestroy` 回调中未反注册
- 手动反注册与注册不配对：条件分支 / 异常路径中遗漏

## 推荐方案

新增类应优先继承 **`KCoreNotifyFilterBase`**（替代直接继承 `IKCoreNotifyFilter`）或 **`KCoreNotifyBase`**（替代直接继承 `IKCoreNotify`）。这两个基类在析构时自动反注册所有已注册的 `IKCoreObject`，从根本上避免遗漏。

若基类尚未可用或不适用于特定场景，已有类应采用"容器管理"模式（见 CN-2）。

---

## 详细规则

### CN-1 新增类禁止直接继承 IKCoreNotifyFilter / IKCoreNotify

**[CRITICAL]**

新建的 Notify 观察者类**禁止**直接继承 `IKCoreNotifyFilter` 或 `IKCoreNotify`。必须继承 `KCoreNotifyFilterBase` 或 `KCoreNotifyBase`，由基类统一管理注册/反注册生命周期。

```cpp
// 错误：直接继承，需手动管理注册/反注册
class MyFilter : public IKCoreNotifyFilter
{
    // 容易遗漏反注册
};

// 正确：继承安全基类
class MyFilter : public KCoreNotifyFilterBase
{
    // 基类析构时自动反注册
};
```

**例外**：若 `KCoreNotifyFilterBase` / `KCoreNotifyBase` 尚未合入或当前模块无法依赖其所在库，按 CN-2 条款要求执行。

---

### CN-2 已有类的注册/反注册必须配对且有容器管理

**[CRITICAL]**

对于已有的直接继承 `IKCoreNotifyFilter` / `IKCoreNotify` 的类：

1. **每次 `Register` 必须有对应的 `UnRegister`**：注册和反注册必须在逻辑上严格配对。
2. **使用容器记录所有已注册对象**：将每次注册的 `IKCoreObject*`（或 `NotifyCenter`）存入容器（如 `std::vector`），确保析构 / destroy 时能遍历反注册。
3. **析构函数中必须反注册所有已注册对象**：析构函数必须遍历容器执行反注册并清空容器。
4. **被观察对象销毁时（`ksoDestroy` 通知）须从容器移除**：在 `OnFilterNotify` / `OnCoreNotify` 中收到 `ksoDestroy` 时，对该对象执行反注册并从容器中移除。

```cpp
// 正确示例：容器管理模式
class TextPaneNotifyFilter : public IKCoreNotifyFilter
{
public:
    ~TextPaneNotifyFilter()
    {
        removeAllRegisteredCoreObject();
    }

    bool registerToCoreObject(IKCoreObject* coreObj)
    {
        if (!coreObj)
            return false;
        if (std::find(m_coreObjects.cbegin(), m_coreObjects.cend(), coreObj) != m_coreObjects.cend())
            return false;
        if (coreObj->RegisterNotifyFilter(this))
        {
            m_coreObjects.push_back(coreObj);
            return true;
        }
        return false;
    }

    bool unRegisterFromCoreObject(IKCoreObject* coreObj)
    {
        auto iter = std::find(m_coreObjects.begin(), m_coreObjects.end(), coreObj);
        if (iter != m_coreObjects.end())
        {
            (*iter)->UnRegisterNotifyFilter(this);
            m_coreObjects.erase(iter);
            return true;
        }
        return false;
    }

    void removeAllRegisteredCoreObject()
    {
        for (auto* obj : m_coreObjects)
            obj->UnRegisterNotifyFilter(this);
        m_coreObjects.clear();
    }

    STDMETHODIMP_(BOOL) OnFilterNotify(ksoNotify* notify) override
    {
        if (notify->notify == ksoNotify::ksoDestroy)
        {
            unRegisterFromCoreObject(notify->coreObj);
        }
        // ...
        return TRUE;
    }

private:
    std::vector<IKCoreObject*> m_coreObjects;
};
```

---

### CN-3 禁止仅在部分路径反注册

**[CRITICAL]**

反注册逻辑不得仅存在于正常退出路径。以下场景**都必须**执行反注册：

- 对象析构（`~ClassName()`）
- 显式 `destroy()` / `_OnDestroy()` / `Release()` 路径
- 被观察对象先于观察者销毁（收到 `ksoDestroy`）
- 多窗口关闭时对应窗口的 `OnPaneLeaveTextEdit` / `OnPaneEventHostTerminate` 等退出事件

**错误模式**：仅在 `destroy()` 中反注册，但对象可能因引用计数归零直接析构而绕过 `destroy()`。

---

### CN-4 禁止 Register 后依赖另一个对象查找来执行 UnRegister

**[WARNING]**

反注册时不得重新通过间接路径（如 `GetTextSelection()` → `QueryInterface` → `UnRegister`）查找已注册对象。原因：反注册时上下文可能已变化（文档已关闭、Selection 已重建），间接查找返回的对象可能不是当初注册时的同一实例。

**正确做法**：注册时将 `NotifyCenter` / `IKCoreObject*` 保存到容器中，反注册时直接从容器中取出使用。

```cpp
// 错误：反注册时重新查找
void OnDestroy()
{
    // pTextSelection 可能已不是注册时的同一个对象
    auto* pTextSelection = GetTextSelection();
    ks_stdptr<IKTextSelectionChangeNotifyCenter> spCenter = pTextSelection;
    spCenter->UnRegister(m_pHelper);
}

// 正确：注册时保存，反注册时直接使用
void OnDestroy()
{
    for (auto& spCenter : m_vecNotifyCenters)
        spCenter->UnRegister(m_pHelper);
    m_vecNotifyCenters.clear();
}
```

---

### CN-5 注册前须防重复注册

**[WARNING]**

调用 `Register` / `RegisterNotifyFilter` 前应检查是否已注册（容器中是否已存在该对象）。重复注册会导致回调被触发多次或反注册时残留。

```cpp
// 正确：注册前检查
bool registerToCoreObject(IKCoreObject* coreObj)
{
    if (std::find(m_coreObjects.cbegin(), m_coreObjects.cend(), coreObj) != m_coreObjects.cend())
        return false; // 已注册，跳过
    // ...
}
```

---

## 审查检查清单

当 diff 中出现以下关键词/模式时，触发本模块审查：

| 触发信号 | 检查项 |
|----------|--------|
| `RegisterNotifyFilter` / `RegisterNotify` / `Register(` | 是否有配对的 UnRegister？是否存入容器？ |
| `UnRegisterNotifyFilter` / `UnRegisterNotify` / `UnRegister(` | 是否从容器移除？是否覆盖所有路径？ |
| 新类继承 `IKCoreNotifyFilter` / `IKCoreNotify` | 是否应改为 `KCoreNotifyFilterBase` / `KCoreNotifyBase`？ |
| 析构函数 / `destroy()` / `_OnDestroy()` | 是否遍历反注册所有已注册对象？ |
| `ksoNotify::ksoDestroy` 处理 | 是否对被销毁对象执行反注册并从容器移除？ |
