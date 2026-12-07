# 平台守卫移除导致类首次在新平台上激活

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「平台守卫移除导致类首次在新平台上激活」。

**编译器难以检测** — 类在新平台上首次实例化，其构造函数和析构函数中可能存在仅在该平台触发的危险行为，编译器无任何提示。

**审查执行要求**：当触发条件满足时，**必须**执行以下步骤，不可省略：

1. **识别新激活的类**：确定被移除守卫包裹的代码创建了哪个类（如 `new FooWidget`）。若该类所在的源文件出现在 diff 中（即使析构函数不在任何 diff hunk 内），视为"最小必要上下文"，**必须**主动读取其析构函数全文。
2. **析构函数必读检查项**：
   - 是否调用单例的终止方法：`singleton->term()`、`->shutdown()`、`->destroy()`、`->uninit()`、`->cleanup()`
   - 是否重置静态变量、清空全局缓存、关闭进程级资源
   - 是否向 IPC / 进程级服务发送"关闭"信号
3. **单进程模式放大危害**：若新平台为 Mac/OHOS/Android（`WPS_ONEPROCESS_MODE`），析构中调用单例 `term()` 的危害尤为严重——单进程下该单例跨组件共享，任意一个 widget 销毁后所有组件均无法再使用该单例（见 wps-oneprocess-features.md OP5.5）。

**真实案例**（本规则来源）：

```cpp
// diff 中：移除 isWindowsOS() 守卫，Mac 首次激活 UserPanelWidget
// 修改前（diff 可见）
if (photo::isWindowsOS() && isSupportAdvertise)
    pUserWidget = new UserPanelWidget(this);

// 修改后（diff 可见）
if (isSupportAdvertise)
    pUserWidget = new UserPanelWidget(this);

// userpanelwidget.cpp 在 diff 中 → 必须主动读取其析构函数：
UserPanelWidget::~UserPanelWidget()
{
    PQingIpcClient::instance()->term();  // ← 终止进程级 IPC 单例，Mac 单进程下导致全量 IPC 永久失效
}
// 正确处理：发现此模式须报 CRITICAL，参见 wps-oneprocess-features.md OP5.5
```
