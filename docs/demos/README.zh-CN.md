# 视频翻译示例

[回到首页](../../README.zh-CN.md) · [English](README.md) · [安装](../installation.zh-CN.md) · [显存、耗时和局限](../verification.zh-CN.md)

点击封面播放带声音的完整样片。页面没有播放控件时，下载 MP4 即可观看。想自己试一次，可以用这段 [25 秒的中文原片](../../examples/dialogue.mp4)。

[20 秒对比视频](cake.compare.mp4)用漫剧最后两句对白对比四个版本，每版 5 秒。依次是[中文原声](../../examples/dialogue.mp4)、同一项目的[本地初稿](cake.en.mp4)和[校对版](cake.edit.en.mp4)，以及 [Seed Audio 翻配、云端 TBDub 对口型的成片](cake.seed-api.en.mp4)。原声版配了英文翻译字幕，其余三版字幕与各自的配音一致。

<a id="routes"></a>

## 漫剧配音 · 中文 → 英语

[![播放全本地英配](cake.en.jpg)](cake.local.en.mp4)

[中文原片，25 秒](../../examples/dialogue.mp4) · [运行命令](../../README.zh-CN.md#features) · [实测记录](../verification.zh-CN.md#routes)

| 播放成片 | 翻译与配音 | 口型同步 |
| --- | --- | --- |
| [全本地](cake.local.en.mp4) | 本地 | 本地 |
| [云端翻配，本地对口型](cake.seed-local.en.mp4) | Seed Audio，指定人名 | 本地 |
| [本地翻配，云端对口型](cake.local-api.en.mp4) | 本地 | 云端 TBDub |
| [全云端](cake.seed-api.en.mp4) | Seed Audio | 云端 TBDub |

四版都从同一段原片开始，分别生成配音。

- **00:17，角色译名**　全云端版把「之夏」译成 Zhixia。云端翻配、本地对口型的版本使用了[术语表](../dubbing-api.zh-CN.md#review)，把名字改成了 Summer。
- **00:20，角色接话**　前一句话还没说完，另一个角色就开口了。可以对比各版的停顿和两人的口型。

<a id="review"></a>

### 校对前后

[本地初稿](cake.en.mp4) · [校对后](cake.edit.en.mp4) · [校对录屏](studio.mp4)

| 原片 | 本地初稿 | 校对后 |
| --- | --- | --- |
| 哦，原来是给…… | Oh, so it's for you. | Oh, so it was for... |
| 你很闲？ | You're so free. | Got nothing better to do? |

这两版来自另一个本地编辑器项目。我们只改了两句台词，重新运行「克隆音色并配音」后，八句对白都生成了新配音。我们试听了第二句，再导出成片。录屏省略了等待时间。

[Seed Audio 按稿配音版](cake.seed-script.en.mp4)使用了改写过的[英文 SRT](../dubbing-api.zh-CN.md#review)。可以在 **00:04** 和 **00:10** 核对两句新台词 “That cake was incredible.” 和 “I'm saving it for you.”。

<a id="soundtrack"></a>

### 已有配音，单独同步口型

这两段使用带原声的视频和已对齐的英语混音，未上传字幕。[运行命令](../dubbing-api.zh-CN.md#mix) · [各片段的口型同步结果](../verification.zh-CN.md#soundtrack)

| 原片 | 云端 TBDub | 对比片段 |
| --- | --- | --- |
| [漫剧配音](../../examples/dialogue.mp4) | [播放英配](cake.lipsync.en.mp4) | **00:13** 右侧红发角色说话，**00:23** 换到左侧黑发角色。 |
| [双人访谈](interview.zh.mp4) | [播放英配](interview.lipsync.en.mp4) | **00:17** 两人接话时，镜头切到另一位说话人。 |

已有字幕时，可以[随混音一起导入](../services.zh-CN.md#soundtrack)。这段[本地口型示例](cake.mix.en.mp4)用了另一份 Seed Audio 1.5 混音和[手动标注的八句时间码](../../examples/dialogue.en.jsonl)。

## 剧情短片与双人访谈 · 跨镜头对白

| 剧情短片 · 英语 → 西班牙语 | 双人访谈 · 中文 → 英语 |
| --- | --- |
| [![顾客与店员](counter.es.jpg)](counter.es.mp4) | [![访谈一问一答](interview.en.jpg)](interview.en.mp4) |
| [英语原片](counter.en.mp4) · [本地西语](counter.es.mp4) · [已有西语混音](counter.mix.es.mp4) | [中文原片](interview.zh.mp4) · [自动英译](interview.en.mp4) · [Studio 校对版](interview.edit.en.mp4) |
| **00:07–00:12** 顾客扯了一下裙摆，才发现裙子穿在别人身上。镜头切到对方时，顾客还在说话。 | **00:05–00:09** 两人一问一答。**00:21** 可以听到「我说晚点儿，又没说换人」后面的笑声。 |

- **双人访谈**　自动版由本地工作台生成。我们又在 Studio 里用原片新建了项目，搜索「又没说换人」，把译文改成 “I said later. I'd still pick him.”。[查看校对、试听和导出录屏](interview-studio.mp4)。录屏已略去等待时间。两个项目独立生成，措辞和音色可能不同。

- **剧情短片**　两个西语版本各有两句只替换了声音，画面保持原样。遇到遮挡或说话人识别有误时，可以在 Studio 里核对角色分配。

## 英语播客 · 英语 → 中文、日语

[英语原片](podcast.en.mp4) · [中文配音](podcast.zh.mp4) · [日语配音](podcast.ja.mp4)

<a href="podcast.zh.mp4"><img src="podcast.zh.jpg" width="176" alt="关于叠毛巾的播客" /></a>

原片约 11 秒，笑点在最后一句「还在叠同一条毛巾」。可以对比中文和日语配音在这句话前的停顿，以及说话时嘴角和下巴的动作。

## 人物近景、手部遮挡与舞台远景

| 原片 | 本地译片 | 对比片段 |
| --- | --- | --- |
| [夜间电台 · 韩语](radio.ko.mp4) | <a href="radio.en.mp4"><img src="radio.en.jpg" width="88" alt="电台" /></a><br> [英语](radio.en.mp4) | **00:08**　停顿后的最后一句，留意暗背景和发际线。 |
| [英语播客 · 英语](email.en.mp4) | <a href="email.fr.mp4"><img src="email.fr.jpg" width="88" alt="播客" /></a><br> [法语](email.fr.mp4) | **00:04**　三个感叹号。留意近景的牙齿和嘴角。 |
| [电商口播 · 中文](review.zh.mp4) | <a href="review.en.mp4"><img src="review.en.jpg" width="88" alt="精华液" /></a><br> [英语](review.en.mp4) | **00:06–00:12**　举起产品、展示质地，手靠近脸。 |
| [知识口播 · 中文](lesson.zh.mp4) | <a href="lesson.es.mp4"><img src="lesson.es.jpg" width="156" alt="配色课" /></a><br> [西班牙语](lesson.es.mp4) | **00:10**　听数字 60、30、10，留意较远的人脸。 |
| [舞台演讲 · 中文](stage.zh.mp4) | <a href="stage.en.mp4"><img src="stage.en.jpg" width="156" alt="舞台" /></a><br> [英语](stage.en.mp4) | **00:06**　短句后停顿。这个样片需要[关闭连续发言合并](../services.zh-CN.md#separate)。 |

## 样片参数

- **本地模型**　早期样片用 Qwen3.5-9B 翻译、Qwen3-TTS 1.7B 配音，通过 LightX2V 运行 TBDub Student（BF16，512 像素）。
- **已有混音**　早期两段样片只取外部译音，手动标注时间码后，再用原片同步口型、合成视频。新版支持直接使用无字幕素材，详见[实测结果与限制](../verification.zh-CN.md#routes)。

- **预览分辨率**　为方便在线播放，横屏视频压缩到 540 或 720 像素高，竖屏视频压缩到 960 像素高。原片编码和运行环境可能不同，详见[实测记录](../verification.zh-CN.md)。

- **早期演示**　[中文原片](https://github.com/user-attachments/assets/83d17d3e-f1da-455e-b217-6ded433ff221) · [英语译片](https://github.com/user-attachments/assets/ffc9e8b9-be30-41cf-aec9-19c4e5c4f54e)。这组样片沿用早期版本，未纳入本次测试。
