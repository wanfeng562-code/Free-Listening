# FreeListen Windows 历史安装包 · Alpha 1–3

本页收录 FreeListen 2.0.0-alpha.1、alpha.2 和 alpha.3 的原始 Windows x64 安装包，供恢复旧版与兼容性排查使用。日常安装请前往 [Alpha 4 发布页](https://github.com/wanfeng562-code/Free-Listening/releases/tag/v2.0.0-alpha.4)。

## 下载与回退

1. 在下方 Assets 中选择所需版本的 .exe 和同名 .sha256 文件。
2. 可在 PowerShell 中运行 `Get-FileHash -Algorithm SHA256 -LiteralPath .\FreeListen_2.0.0-alpha.1_x64-setup.exe`，将文件名换成下载的版本，并与同名校验文件比对。
3. 回退前退出程序，备份完整桌面数据目录。旧版可能无法读取新版数据库，建议使用隔离数据目录或对应版本的备份。

这三次构建没有各自的 Git 源码快照。归档标签只收录说明与校验值，GitHub 自动生成的 Source code 压缩包只含归档索引。请从 Assets 下载实际安装程序。

## 原始安装包 SHA-256

- `FreeListen_2.0.0-alpha.1_x64-setup.exe`  `969d885ceda4eac493050b07efeeaf2edc10d4c636843f732309bfb09d467fb2`
- `FreeListen_2.0.0-alpha.2_x64-setup.exe`  `07e57e26186e3e8ebb2dd1443dddd4e3efba7262afe415aa71be953ba153be21`
- `FreeListen_2.0.0-alpha.3_x64-setup.exe`  `b030334a8d396361545598a65961d88a513397c7b81bdfedf88393e3a4152bfb`
