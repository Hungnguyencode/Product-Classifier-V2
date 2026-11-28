# R01 · Tổng kết nghiên cứu AI

## Quyết định engine

PO chốt **V2 Baseline `v2-po-direction-1` với một GPU** làm mặc định cho Phase 7. Worker C05 gọi cấu hình engine mặc định với `candidate=None`. Giữ V1 frozen để tái lập nghiên cứu. Lưu trữ A, B, C và B2 dưới dạng policy thử nghiệm trong lane verification, cùng mã và bằng chứng hiện có. Quyết định này không đổi runtime, prompt hay model. Kết thúc thử nghiệm và tối ưu AI.

Candidate B cải thiện trên bộ phát triển C09, nhanh hơn trong H03 và nhỉnh hơn trong nhóm 149 dòng đã qua sàng lọc. Trên toàn bộ H03, B có accuracy, recall và F1 có trọng số thấp hơn theo nhãn tham chiếu đã khóa. Cổng accuracy và F1 đã định trước đều trượt. Chọn giữ V2 dựa trên các cổng và điểm ước lượng toàn mẫu. Khoảng tin cậy của chênh lệch chất lượng vẫn bao gồm 0.

## V1 lịch sử và C08

V1 lịch sử có 4.409 dòng, gồm **514 PER, 3.368 FIX, 527 failed**, coverage 3.882/4.409 = **88,05%**. Tập 600 được lấy từ 3.882 dòng đã phân loại, theo strata V1 và provider. Hai mốc nhãn người được giữ nguyên. Với workbook gốc, weighted accuracy / precision / recall / F1 là 82,6059 / 95,8922 / 42,9713 / 59,3477%. Với nhãn PO chốt cho C08, các giá trị là 83,042024 / 95,892158 / 43,615114 / 59,958845%, TP/FP/FN/TN = 190/10/76/324. Ước tính thời gian chạy V1 lịch sử thiếu log xác minh đầy đủ. [Baseline V1](../../BENCHMARK_BASELINE.md), [nhãn PO C08](C08_REPORT.md).

| C08, cùng 600 nhãn PO | Accuracy / Precision / Recall / F1 conditional weighted (%) | Accuracy all-cohort weighted | Coverage raw | Failed media / inference | Thời gian xử lý |
|---|---|---:|---:|---:|---:|
| V1 lịch sử | 83,0420 / 95,8922 / 43,6151 / 59,9588 | 83,0420% | 100% theo thiết kế mẫu | 0 / 0 trong mẫu | — |
| V1 replay | 79,4976 / 99,0279 / 33,1803 / 49,7060 | 73,6281% | 93,50% | 34 / 5 | 8.200,54 s |
| V2 Baseline | 84,5775 / 93,7084 / 53,4252 / 68,0523 | 78,3422% | 94,00% | 34 / 2 | 3.842,53 s |

V1 replay và V2 dùng cùng snapshot đã đóng băng, với 986/1.089 tham chiếu có byte. Setup tương ứng 127,91 s và 135,33 s. V2 tăng recall và F1 so với V1 replay, giảm precision, và có accuracy all-cohort thấp hơn V1 lịch sử trên mẫu vốn đã lọc theo đầu ra V1. Mức đầy đủ media của V1 lịch sử chưa xác định. Đây là hai phép so sánh riêng. Báo cáo GPU C08 có breakdown snapshot, provider, loại lỗi và số dòng bị loại khỏi cặp cùng phân loại.

## C09 và C10 · Phát triển trên nhãn PO C08

Challenge C09 chọn có chủ đích 95 dòng từ C08, gồm nhóm FN, FP, lỗi parser và đối chứng. Điểm V2 được chiếu từ dự đoán C08 đã lưu, trọng số giữ theo C08. Kết quả chỉ phục vụ chọn candidate.

| Challenge 95 dòng | Accuracy / Precision / Recall / F1 conditional weighted (%) | Coverage raw | Thời gian xử lý |
|---|---|---:|---:|
| V2 tham chiếu | 50,78 / 40,18 / 8,42 / 13,93 | 97,89% | — |
| A | 61,70 / 73,07 / 26,87 / 39,29 | 100% | 674,37 s |
| B | 70,83 / 97,88 / 37,57 / 54,30 | 100% | 558,83 s |
| C | 67,98 / 97,47 / 31,39 / 47,49 | 100% | 616,08 s |

B được chọn từ challenge để chạy đủ 600. Trên 600 dòng, B có 181 TP, 1 FP, 80 FN, 304 TN và 34 failed do media. V2 Baseline có 192 TP, 7 FP, 69 FN, 296 TN và 36 failed. Trọng số khác nhau giữa các dòng nên raw FN và weighted recall có thể đổi theo hai hướng.

| C08/C09/C10, 600 dòng | Accuracy / Precision / Recall / F1 conditional weighted (%) | Accuracy / Recall all-cohort weighted (%) | Coverage raw | Giây/dòng xử lý |
|---|---|---|---:|---:|
| V2 Baseline | 84,5775 / 93,7084 / 53,4252 / 68,0523 | 78,3422 / 52,2656 | 94,00% | 6,4042 |
| B C09 | 86,1797 / 99,5787 / 55,0736 / 70,9225 | 80,1973 / 53,8782 | 94,33% | 5,7948 |
| B2 C10 | 85,9141 / 99,1542 / 54,5455 / 70,3764 | 79,7632 / 53,3616 | 94,17% | 5,9764 |

B2 đạt hai cổng precision ≥95% và tốc độ; trượt bốn cổng giữ coverage, giữ weighted all-cohort accuracy, giữ weighted all-cohort recall và tăng weighted conditional F1. B2 có 34 lỗi media và 1 lỗi inference. Kết quả chốt B làm candidate duy nhất vào H03. [Thiết kế C09](C09_REPORT.md), [thiết kế và cổng C10](C10_REPORT.md).

## H03 · So sánh cuối V2 với B

Đã đối chiếu SHA-256 báo cáo chính thức `55dd4c5d5259f74f684f6e2ef8172d438d87867f07541387509eda5ccd3f2520` và khóa nhãn `09b283a3e53b12b7774bc17759cfe89c733cd41977a5b514f081933ef43e2741`. Hai receipt khớp ticket, attempt hash, checkpoint hash và manifest. Mỗi arm có đúng một lượt được chấp nhận, 200/200 đã xử lý và 0 pending. SQLite read-only kiểm tra đủ bản ghi và integrity. Tái dựng hai tệp predictions từ attempt đã xác thực và coverage của bundle cho kết quả trùng từng byte. Tái tính evaluator khớp toàn bộ báo cáo chính thức. Các kiểm tra chạy cục bộ, giữ nguyên artifact.

Nguồn nhãn H03 là `ai_generated_unreviewed`, 75 PER, 92 FIX và 33 `UNABLE_NO_MEDIA`. Hai bản workbook sao chép cùng bộ nhãn, chưa có rà soát PO được ghi nhận. Kết quả đo độ khớp với tham chiếu AI. C08/C09/C10 dùng nhãn PO từ một mẫu phát triển khác.

| H03 toàn mẫu | V2 Baseline | Candidate B `v2.1-b-1` |
|---|---:|---:|
| Weighted conditional accuracy | 90,517401% | 89,072464% |
| Weighted conditional precision | 97,189084% | 97,975763% |
| Weighted conditional recall | 65,908549% | 59,391109% |
| Weighted conditional F1 | 78,549166% | 73,953166% |
| Weighted all-cohort accuracy trên nhãn đã biết | 89,753566% | 89,072464% |
| Raw accuracy conditional / all-cohort trên nhãn đã biết | 89,76% / 89,22% | 85,03% / 85,03% |
| Submitted coverage raw / weighted | 83,00% / 76,96% | 83,50% / 77,62% |
| Đầu ra PER / FIX / failed | 64 / 102 / 34 | 54 / 113 / 33 |
| Failed media / inference | 33 / 1 | 33 / 0 |
| Xử lý mỗi dòng, gồm failed | 5,954437 s | 4,902700 s |
| Setup / xử lý / wall | 116,00 / 1.190,89 / 1.309,37 s | 121,85 / 980,54 / 1.104,90 s |

Coverage dùng đủ 200 dòng. Conditional dùng các dòng có nhãn tham chiếu hợp lệ và đã phân loại, lần lượt 166 và 167. All-cohort trên nhãn đã biết dùng 167 dòng và tính thất bại là sai trong accuracy, đồng thời tính lỗi ở PER tham chiếu vào mẫu số recall. So sánh cặp cùng phân loại có 166 dòng. Biên missing-label dùng cả trọng số của 33 dòng chưa biết. Vì cả hai arm đều không phân loại được 33 dòng đó, biên weighted accuracy trên đủ 200 dòng thu về 69,67% và 69,14%. Biên weighted recall lần lượt 31,33–65,91% và 28,23–59,39%. Các khoảng biên này xử lý thiếu nhãn, còn sai số của nhãn AI đã biết chưa được định lượng.

| Weighted conditional, CI 95% | V2 | B | B − V2 (điểm phần trăm) |
|---|---:|---:|---:|
| Accuracy | 85,84–94,76% | 83,75–93,76% | −5,90 đến +2,70 |
| Precision | 93,61–99,67% | 94,53–99,79% | −0,60 đến +3,14 |
| Recall | 51,98–80,12% | 45,57–74,22% | −23,01 đến +9,59 |
| F1 | 67,43–87,99% | 61,95–84,71% | −17,14 đến +7,36 |
| Submitted coverage | 72,86–80,74% | 74,05–81,17% | +0,01 đến +2,01 |

CI dùng 2.000 lần bootstrap phân tầng, có hiệu chỉnh tổng thể hữu hạn và cặp lấy mẫu chung. Chúng áp dụng cho toàn mẫu vận hành với tình trạng media và leakage quan sát được. Bốn CI chênh lệch chất lượng chứa 0. Chưa có bằng chứng thống kê xác lập ưu thế chất lượng.

| Nhóm leakage | Dòng / nhãn đã biết | Coverage raw V2 / B | Accuracy weighted conditional V2 / B | F1 weighted conditional V2 / B |
|---|---:|---:|---:|---:|
| Qua sàng lọc | 149 / 149 | 99,33% / 100% | 88,9460% / 89,2440% | 76,5632% / 76,8581% |
| Chưa đủ media xác minh | 48 / 15 | 31,25% / 31,25% | 100% / 86,23% | 100% / 0% |
| Trùng tập phát triển | 3 / 3 | 100% / 100% | 100% / 100% | 100% / 100% |

B nhỉnh hơn khoảng 0,30 điểm accuracy và 0,29 điểm F1 trên 149 dòng. Các nhóm báo riêng theo mô tả và giữ trọng số thiết kế gốc. Media có sẵn và fingerprint chỉ hỗ trợ sàng lọc overlap quan sát được. Chưa xác lập tính độc lập hoặc tính đại diện cho 3.601 sản phẩm của nhóm 149.

### Cổng đã khóa

| Cổng vận hành Candidate B | Bằng chứng H03 | Kết quả |
|---|---|---|
| Weighted conditional precision ≥90% | 97,975763% | Đạt |
| Weighted conditional accuracy ≥ V2 | 89,072464% so với 90,517401% | Trượt |
| Weighted conditional F1 ≥ V2 | 73,953166% so với 78,549166% | Trượt |
| Lỗi inference/runtime ≤1% trên 200 dòng | 0/200 | Đạt |
| Trung bình xử lý trong [5, 7] s/dòng | 4,902700 s/dòng, nhanh hơn cận dưới 5 s | Trượt theo cổng gốc |

Kết quả chính thức `operational_screen_pass=false`. V2 đạt mục tiêu điểm ước lượng weighted conditional accuracy ≥90%, precision ≥90% và 5–7 s/dòng. B đạt precision, còn accuracy, recall, F1 và khoảng thời gian gốc đều trượt theo evaluator. Cả hai dưới mục tiêu weighted recall ≥80%, F1 ≥84% và mốc tham chiếu submitted coverage ≥88,05% ở cả raw lẫn weighted trên H03. Coverage lịch sử V1 thuộc quần thể khác. G6 cần PO chấp nhận giới hạn bằng chứng và các mục tiêu chưa đạt trước cổng phát hành. [Checklist Phase 7](R01_PHASE7_READINESS.md).

### Định danh nguồn tổng hợp

| Báo cáo lưu cục bộ | SHA-256 |
|---|---|
| C08 paired GPU | `bad226a4e5a7bf2f5765a54495a5aeebce6420ef4314441a832b9170e5b5ecd8` |
| C09 A challenge | `2856e28a17495414de63919af85b859f6b0f7c92cf6f38c6fecbd10b22f68194` |
| C09 B challenge | `fc5bad021f7b856050e986802ff63a165a369c289cceb8401494878106a11ac7` |
| C09 C challenge | `544d2054fe2393585ea529edb1955a325badcf0237a70d421e430febfc06d980` |
| C09 B 600 | `67b4313a91c0df40f30b86a5187aced27f1ad5177368c5d00ad476f0aa2bd4d3` |
| C10 B2 600 | `11c3a9ef8b063ca1478566dbecd722761d04b5a8096ae02fd336f81066f5afca` |
