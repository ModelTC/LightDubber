# 视频翻译样片与原片

[回到首页](../../README.zh-CN.md) · [English](README.md) · [安装](../installation.zh-CN.md) · [显存、耗时和局限](../verification.zh-CN.md)

点封面播放译片。想复跑时，下载[第一段原片](../../examples/dialogue.mp4)。它和本页的其他 MP4 都保留了完整的声音。代码托管平台没有显示播放器时，可以选择下载。

[《草莓蛋糕》20 秒对照](cake.compare.mp4)截取了最后两句对白。每段 5 秒，依次是[中文原声](../../examples/dialogue.mp4)、同一工程的[本地初稿](cake.en.mp4)和[人工校对版](cake.edit.en.mp4)，以及 [Seed Audio 自动英配、云端 TBDub 对口型](cake.seed-api.en.mp4)。第一段的英文字幕供对照，后三段字幕按各自的配音标注。

<a id="routes"></a>

## 草莓蛋糕 · 同一段短剧的四种英配

[![播放全本地英配](cake.en.jpg)](cake.local.en.mp4)

[中文原片，25 秒](../../examples/dialogue.mp4) · [运行命令](../../README.zh-CN.md#features) · [实测记录](../verification.zh-CN.md#routes)

| 播放成片 | 翻译配音 | 口型同步 |
| --- | --- | --- |
| [全本地](cake.local.en.mp4) | 本地 | 本地 |
| [只用云端翻配](cake.seed-local.en.mp4) | Seed Audio，指定人名 | 本地 |
| [只用云端口型](cake.local-api.en.mp4) | 本地 | 云端 TBDub |
| [全云端](cake.seed-api.en.mp4) | Seed Audio | 云端 TBDub |

四条都从同一份原片独立生成。**00:17** 提到「之夏」，全云端版用 Zhixia，第二条加了[词表](../dubbing-api.zh-CN.md#review)，用 Summer。**00:20** 再听一遍被打断的那句话，留意说话人换了以后，画面里谁在动嘴。

<a id="review"></a>

### 改两句台词

[本地初稿](cake.en.mp4) · [校对后](cake.edit.en.mp4) · [校对录屏](studio.mp4)

| 原片 | 本地初稿 | 校对后 |
| --- | --- | --- |
| 哦，原来是给…… | Oh, so it's for you. | Oh, so it was for... |
| 你很闲？ | You're so free. | Got nothing better to do? |

这两版来自另一个本地编辑器项目。保存译文后，先运行到「克隆音色并配音」，试听第二句，再导出成片。八句都重新配了音。录屏剪去了等待时间。

[Seed Audio 按稿配音](cake.seed-script.en.mp4)用[目标语 SRT](../dubbing-api.zh-CN.md#review)改写了两句台词。**00:04** 听 “That cake was incredible.”，**00:10** 听 “I'm saving it for you.”。这版特意改了剧情，用来检查模型是否按稿配音。

<a id="soundtrack"></a>

### 已有配音，只做口型

下面两条只提供带对白的原片和对齐的英语混音，没有上传字幕。[复现命令](../dubbing-api.zh-CN.md#mix) · [口型覆盖情况](../verification.zh-CN.md#soundtrack)

| 原片 | 云端 TBDub | 看哪里 |
| --- | --- | --- |
| [短剧](../../examples/dialogue.mp4) | [播放英配](cake.lipsync.en.mp4) | **00:13** 看右侧红发角色，**00:23** 看左侧黑发角色。 |
| [双人访谈](interview.zh.mp4) | [播放英配](interview.lipsync.en.mp4) | **00:17** 切镜时，留意两人交接对白。 |

有逐句时码也可以[随混音一起导入](../services.zh-CN.md#soundtrack)。[本地口型示例](cake.mix.en.mp4)用了另一份已有的 Seed Audio 1.5 混音和[人工整理的八句时间轴](../../examples/dialogue.en.jsonl)。

## 两个人接话时，镜头给了谁？

| 干洗店 · 英语 → 西班牙语 | 访谈 · 中文 → 英语 |
| --- | --- |
| [![顾客与店员](counter.es.jpg)](counter.es.mp4) | [![访谈一问一答](interview.en.jpg)](interview.en.mp4) |
| [英语原片](counter.en.mp4) · [本地西语](counter.es.mp4) · [已有西语混音](counter.mix.es.mp4) | [中文原片](interview.zh.mp4) · [自动英译](interview.en.mp4) · [Studio 校对版](interview.edit.en.mp4) |
| **00:07–00:12**　顾客发现自己扯的是别人的裙摆。注意镜头切到听众时，声音是否还连得上。 | **00:05–00:09**　从提问到回答。**00:21**　听「我说晚点儿，又没说换人」后面的笑声。 |

访谈的自动版由普通工作台生成。我们又在 Studio 打开原片，从配音结果里搜出「又没说换人」，把英文改成 “I said later. I'd still pick him.”。[看这句修改前后的试听和导出](interview-studio.mp4)。录屏保留原界面，略过推理等待。两个入口各自保存工程，自动措辞和配音可能不同。

干洗店的两版都保留了两句只有声音替换的对白。遇到遮挡或找不到说话人时，可以从成片回看，再决定要不要在 Studio 里改人物。

## 同一条播客，听中文和日语

[英语原片](podcast.en.mp4) · [中文配音](podcast.zh.mp4) · [日语配音](podcast.ja.mp4)

<a href="podcast.zh.mp4"><img src="podcast.zh.jpg" width="176" alt="关于叠毛巾的播客" /></a>

约 11 秒的一句话。最后才说到「还在叠同一条毛巾」。比较两版包袱前的停顿，再留意嘴角和下巴。

## 近景、手部遮挡和远景

| 原片 | 本地译片 | 观察位置 |
| --- | --- | --- |
| [夜间电台 · 韩语](radio.ko.mp4) | <a href="radio.en.mp4"><img src="radio.en.jpg" width="88" alt="电台" /></a><br> [英语](radio.en.mp4) | **00:08**　停顿后的最后一句，留意暗背景和发际线。 |
| [邮件玩笑 · 英语](email.en.mp4) | <a href="email.fr.mp4"><img src="email.fr.jpg" width="88" alt="播客" /></a><br> [法语](email.fr.mp4) | **00:04**　三个感叹号。留意近景的牙齿和嘴角。 |
| [精华液测评 · 中文](review.zh.mp4) | <a href="review.en.mp4"><img src="review.en.jpg" width="88" alt="精华液" /></a><br> [英语](review.en.mp4) | **00:06–00:12**　举起产品、展示质地，手靠近脸。 |
| [配色课 · 中文](lesson.zh.mp4) | <a href="lesson.es.mp4"><img src="lesson.es.jpg" width="156" alt="配色课" /></a><br> [西班牙语](lesson.es.mp4) | **00:10**　听数字 60、30、10，留意较远的人脸。 |
| [舞台演讲 · 中文](stage.zh.mp4) | <a href="stage.en.mp4"><img src="stage.en.jpg" width="156" alt="舞台" /></a><br> [英语](stage.en.mp4) | **00:06**　短句后停顿。这个样片需要[关闭连续发言合并](../services.zh-CN.md#separate)。 |

## 这些片子怎么做的

早期本地样片使用 Qwen3.5-9B 翻译、Qwen3-TTS 1.7B 配音，LightX2V 运行 TBDub Student，BF16，512 像素。已有混音的两版只取外部译音，人工整理时间轴，用原片重做口型与合成。这两段旧样片的制作条件与新版独立口型不同。[查看无字幕实测和限制](../verification.zh-CN.md#routes)。

视频已压缩，方便在线播放。横屏预览高 540 或 720 像素，竖屏预览高 960 像素。原素材的压缩版本和本地运行环境可能不同。源码和部署命令见[运行记录](../verification.zh-CN.md)。

**早期演示**　[中文原片](https://github.com/user-attachments/assets/83d17d3e-f1da-455e-b217-6ded433ff221) · [英语译片](https://github.com/user-attachments/assets/ffc9e8b9-be30-41cf-aec9-19c4e5c4f54e)。这组沿用早期仓库的演示，本次没有重测。
