# 从已有空模板创建五种教学工程

适用环境为本项目安装完成后的 Windows x64、Python 3.12、Gmsh 和 EDEM 2024.0 随附的 EDEMpy。所有操作经过独立的本地 MCP 进程。不会启动求解、修改原模板或改变全局注册。

## 先核对空模板

默认路径由 EDEM_LAB_ROOT 下的 Seed/Lab.dem 确定。请在专用目录准备自己有权使用的完整空工程并传入绝对路径。不要只复制 .dem 文件。模板必须在 runs 目录之外，不能放在磁盘根目录。只使用已经关闭且没有未保存修改的工程。

脚本检查格式版本、时间零点、单帧、无自定义材料、粒形、几何、工厂及外部引用。它复用已有模板。原生 Creator 从零新建仍待验证。通用安装包不附带厂商工程或任何人的试验记录。

## 在项目根目录执行

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -IB -X utf8 examples/scene_pack/build.py --case drum
```

上面的命令读取模板，生成转鼓 STEP，预览导入并校验几何。省略 --case 可预览全部。若要使用另一份授权模板，在命令尾部添加 --seed 和 .dem 的绝对路径。确认几何和教学设定后再生成独立工程。

```powershell
& $py -IB -X utf8 examples/scene_pack/build.py --copies --case mixer --case auger
```

加 --copies 并省略 --case 可创建五种工程。仅用于开发验收的 --negative-tests 必须与 --copies 同用，会核对过期计划、重复提交、错误 ID 和非空模板的拒绝结果。每次运行用独立目录，失败时保留 progress.json 及工具响应便于排查。

|选择|几何与运动输入|预定分析|
|---|---|---|
|hopper|出口直径 50 mm，固定|核对下行穿越量|
|drum|内径 200 mm，长 300 mm，绕 +X 转 10 rpm|复核料面与转动稳定性|
|mixer|双入口，绕 +Z 转 10 rpm|2 × 2 × 2 分箱分析|
|seeder|8 mm 单球，14 mm 孔，绕 +Z 转 10 rpm|核对下行过孔记录|
|auger|80 mm 螺距，绕 +X 转 −30 rpm|核对参考点、轴功率和扭矩|

## 核对产物

- 运行目录显示在终端首行。成功时查看 results.json 的 cases、source_before、source_after。应用后各 cases 下的 path 指向新发布的工程，旁边记录 STEP、几何角色、网格检查及分析入口。independent_reopen 表示另一个进程已读回。预览不产生完整工程。
- teaching.json 的教学物性沿用仓库 make.py 中的 Hopper 示例。geometry.py 定义几何。build.py 给出教学粒径、接触配对、边界、方向和时间。每个入口设 12 粒，速率 20 粒/秒。这里只检查设定，实际生成数、流量、混合质量和功率要由真实结果判断。
- 脚本按包围盒唯一匹配实体，再读回对象 ID。网格体积与建模实体相对差超过 2.5% 或出现拓扑异常时停止。该阈值为本组教学案例选用，不能外推为实际设备公差。修改几何后需重新预览及绑定 ID，不要移植其他副本的数字编号。
- 真实设备须替换尺寸、密度、接触、粒径、工况和观测依据，重新审查物理假设。签名、许可证、适用引擎和运行预算均需独立核实。
