# 从表1生成表2

安装项目后，使用稳定包命令：

```powershell
zongce-fill-table2 --table1 <表1文件或目录> --template <表2模板.xlsx> --output <输出.xlsx>
```

`--table1-sheet`、`--table2-sheet` 和 `--meta-sheet` 可在模板使用非默认工作表名时指定。输入和输出通常含个人信息，应保存在 Git 忽略的本地目录中。
