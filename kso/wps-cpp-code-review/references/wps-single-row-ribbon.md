# 单行Ribbon规范

本文件为 SKILL.md 中 [单行Ribbon] 模块提供审查条款。

## 背景

Shell 命令框架约定：**Command 管逻辑与状态，Widget 只是视图**。

- 入口为 `KCommand::requestWidget(parent, purpose)`，按 `Pocket` / `Inline` / `Extended` 分发到 `createPocketWidget` / `createInlineWidget` / `createExtendedWidget`。
- **每次 `requestWidget` 都会 `new` 一个新控件并返回**，框架层不缓存、不复用 Widget。
- 同一条 Command 可被多次请求：Ribbon 主区、单行折叠下拉、快捷访问栏、浮动/迷你工具栏、菜单嵌入等。
- Widget 通过信号监听 Command（如 `changed()` → `on_commandChange()`）刷新视图；用户操作再回传 Command（如 `toggled` → `onToggled`）。状态应以 Command 为准。

单行 Ribbon 折叠会再次 `requestWidget` → `createPocketWidget`；下拉关闭后控件随父窗口销毁。若 Command 用**单个成员**缓存「最后一次」创建的 Widget，将破坏一对多关系：成员被覆盖，旧控件销毁后成员变空/`QPointer` 失效，后续 `update` / 槽函数解引用 → **崩溃**；即便指针仍有效，也可能操作到错误的那一个控件。

`KCommand::raise()` 注释标明「此 Command 不能创建多个 Widget」——说明**默认即一对多**，不能多建的是特例。

---

## 详细规则

### SR-1 禁止在 Command 中缓存唯一 Widget 指针

**[CRITICAL]**

在 `createPocketWidget` / `createInlineWidget` / `createExtendedWidget`（或等价创建路径）中，**禁止**将本次创建的控件赋给 Command 的单一成员（含裸指针、`QPointer`、智能指针），并在后续 `update` / `ksoUpdate` / 槽函数 / 同步逻辑中依赖该成员代表「当前唯一视图」。

```cpp
// 错误：一对多被收成一对一；折叠再次 create 后成员被覆盖，旧控件销毁则空指针/错对象
QWidget* MyCommand::createPocketWidget(QWidget* parent)
{
	m_radioBtn = new KRadioButton(this, parent);
	return m_radioBtn;
}

void MyCommand::_onToggled(bool bChecked)
{
	m_radioBtn->blockSignals(true); // 可能已销毁，或不是 sender
	setCheckedHint(bChecked);
	m_radioBtn->blockSignals(false);
}

// 正确：不缓存；需要操作发信号的控件时用 sender()
QWidget* MyCommand::createPocketWidget(QWidget* parent)
{
	return new KRadioButton(this, parent);
}

void MyCommand::_onToggled(bool bChecked)
{
	KRadioButton* radioBtn = qobject_cast<KRadioButton*>(sender());
	Q_ASSERT(radioBtn);
	if (!radioBtn)
		return;
	radioBtn->blockSignals(true);
	setCheckedHint(bChecked);
	radioBtn->blockSignals(false);
}
```

**例外（须同时满足）**：

1. 文档/注释明确该 Command **不会**被多次 `requestWidget`（与 `raise()` 同类特例）；且
2. 有证据证明所有调用路径只会创建一次；且
3. 即使如此，后续访问仍须判空（`QPointer`）或改用信号驱动。

仅「目前双行 Ribbon 看起来只创建一次」**不构成**例外——单行折叠会二次创建。

---

### SR-2 状态同步须面向全部存活 Widget，禁止只刷缓存指针

**[CRITICAL]**

当 Command 状态变化需要回写多个视图（勾选、文本、使能、数值等）时：

1. **优先**：改 Command 状态并 `emit changed()` / 既有通知，由各 Widget 自行 `on_commandChange` 刷新（推荐）。
2. **若必须主动遍历控件**：使用容器（如 `QVector<QPointer<T>>`）在每次 create 时 `push_back`，同步前清理已销毁项，再遍历全部非空指针；**禁止**只更新「最后一次 create」的成员。
3. **禁止**在同步路径假定「成员指针 == 唯一存活控件」。

```cpp
// 正确：多实例容器 + 清理已销毁项
void MyRadioCommand::syncStatus(bool checked)
{
	for (int i = m_radioBtnVector.size() - 1; i >= 0; --i)
	{
		if (m_radioBtnVector[i].isNull())
			m_radioBtnVector.removeAt(i);
	}
	for (const auto& radioButton : m_radioBtnVector)
	{
		if (!radioButton)
			continue;
		radioButton->blockSignals(true);
		radioButton->setChecked(checked);
		radioButton->blockSignals(false);
	}
	setCheckedHint(checked);
}
```

若 diff 仍保留单一 `m_xxx` 赋值，同时又维护容器，须删除对单一成员的赋值与依赖（避免双轨不一致）。

---

### SR-3 交互回调须绑定实际触发的 Widget

**[CRITICAL]**

在由 Widget 信号触发的槽（`onToggled`、`onValueChanged`、点击/编辑完成等）中，若需对**当前触发控件** `blockSignals`、读值、改局部 UI：

- 必须通过 `sender()`（或信号参数中携带的控件指针）定位实例；
- **禁止**改用 Command 缓存的「最近一次」Widget 成员。

子类重写 `createPocketWidget` 并 `disconnect`/`connect` 时，应对**本次返回的 widget**操作，不得依赖基类已删除或即将失效的缓存成员。

```cpp
// 正确：对本次创建的实例改信号连接
QWidget* MyValueRadioCommand::createPocketWidget(QWidget* parent)
{
	QWidget* widget = Base::createPocketWidget(parent);
	KRadioButton* radioBtn = qobject_cast<KRadioButton*>(widget);
	Q_ASSERT(radioBtn);
	if (radioBtn)
	{
		disconnect(radioBtn, SIGNAL(toggled(bool)), this, SLOT(onToggled(bool)));
		connect(radioBtn, &KRadioButton::clicked, this, &MyValueRadioCommand::onToggled);
	}
	return widget;
}
```

---

### SR-4 新增/修改 create*Widget 时的自检

**[WARNING]**

当 diff 新增或修改 `createPocketWidget` / `createInlineWidget` / `createExtendedWidget`，或新增会进入 Ribbon/折叠区的 Command 时，审查须确认：

| 检查项 | 要求 |
|--------|------|
| 成员缓存 | 无「create 赋值 `m_widget`/`m_btn`/`m_combo`… + 他处解引用」模式 |
| 读写数值 | 不通过持有指针读控件值；用信号槽把值同步进 Command 状态 |
| update/ksoUpdate | 不访问可能已销毁的单一 Widget 成员；优先 `changed()` 驱动或遍历 `QPointer` 容器 |
| 判空 | 若历史代码暂保留 `QPointer` 成员，解引用前必须判空，且不得将其视为唯一实例 |

改进方向与既有合入一致：移除 Command 内 widget 成员缓存，改为信号/槽驱动；或显式多实例容器。

---

## 审查检查清单

当 diff 中出现以下关键词/模式时，触发本模块审查：

| 触发信号 | 检查项 |
|----------|--------|
| `createPocketWidget` / `createInlineWidget` / `createExtendedWidget` | 是否把返回控件赋给单一成员？后续是否解引用该成员？ |
| `requestWidget` | 调用方是否假定只创建一次？ |
| `m_.*(?:Widget\|Btn\|Button\|Combo\|Edit\|Label\|Spin\|Check\|Panel)` 在 create 中赋值 | 是否违反 SR-1？ |
| `update` / `ksoUpdate` / `syncStatus` 访问上述成员 | 是否违反 SR-2？是否只刷最后一个实例？ |
| `onToggled` / `onValueChanged` / `blockSignals` 使用成员而非 `sender()` | 是否违反 SR-3？ |
| Ribbon / 单行 / 折叠 / `KRbLogicFoldGroup` / pocket 相关改动 | 是否考虑二次 `createPocketWidget` 与销毁？ |
