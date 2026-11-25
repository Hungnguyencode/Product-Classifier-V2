# C01 · Kiểm toán pipeline legacy

`M` là notebook Main `Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb`. `R` là notebook Resume `Product_Classifier_Kaggle_RESUME_4015_DETAILED_LOG.ipynb`. `D` là notebook JSON `download`. Ký hiệu `M15:67` chỉ cell JSON zero-based 15, dòng nguồn one-based 67. “Đã lưu” trong phần runtime chỉ các output và metadata có sẵn trong nguồn.

## Nguồn và lineage

Cả **9/9** tệp khớp kích thước và SHA-256 với [manifest](../../evidence/SOURCE_MANIFEST.json). Không thiếu tệp nào trong inventory.

| Nguồn | Xác minh và vai trò |
|---|---|
| Main, Resume, `download` | JSON notebook. So nguồn từng cell thực thi, đọc output đã lưu và giải mã literal nhúng vào bộ nhớ. |
| `merged_designs_02-11-26.csv` | Root với 4.409 dòng, 6 provider, 5.568 mục design không rỗng sau trim, 5.561 lượt sau dedup chính xác trong từng dòng. |
| `final_personalized.csv`, `final_fixed.csv`, `final_failed.csv` | Đối chiếu theo `row_index` zero-based, mỗi index xuất hiện đúng một lần. `csv_data_row = row_index + 1`, `csv_file_line = row_index + 2` theo metadata xuất. Sáu trường gốc bằng nhau toàn bộ. |
| `Product_Classifier_Benchmark_600_Design_Sat_Human_Label.xlsx` | `Scoring` đối chiếu `Blind_600`, `Sampling` và final. Tính lại confusion matrix và metrics từ nhãn cùng trọng số gốc. |
| `FN_78_AI_FIX_Human_PER_review (1).xlsx` | `FN78_Review` khớp đúng tập 78 false negative của `Scoring` theo sample ID, index và hai nhãn. Cột ghi chú xác minh trống. Đây là tập phân tích lỗi phát triển. |

```mermaid
flowchart LR
  CSV["CSV nhúng hoặc INPUT_CSV"] --> ROW["Root, row_index, chữ ký"]
  OLD["Checkpoint nhúng của Resume"] --> CP["Restore JSONL và image cache"]
  ROW --> CP
  ROW --> MEDIA["Fetch và decode, thumbnail fallback"]
  MEDIA --> A["OCR, YuNet, CLIP"]
  A --> Q["Qwen, parser, image cache"]
  CP --> Q
  Q --> C["combine_row"]
  C --> J["Append JSONL, fsync"]
  J --> X["CSV, summary, ZIP của notebook"]
  J -. "Đối chiếu theo row_index" .-> F["Ba CSV cuối có metadata hậu xử lý"]
  F --> B["Benchmark 600"]
  B --> FN["FN78"]
```

## Toàn bộ cell thực thi

M và D có 11 cell code với nguồn giống từng byte và cùng index. R có 12 cell code. Trong R, chín cell giữ nguyên nguồn. Các cell M5/R5 khác đúng dòng 31. M19/R21 thay đổi vòng lặp để log. R9 là cell restore thêm. Các index sau thuộc Markdown. M/D có 0, 1, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22. R có 0, 1, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24. Chúng chứa mô tả, hướng dẫn chạy, QA và resume.

| M / R | Dòng nguồn và phụ thuộc |
|---|---|
| 2 / 2 | Dòng 1 chạy IPython `%pip` với chế độ `only-if-needed`. Ranges trong lệnh gồm transformers `>=5.7,<6`, accelerate `>=1.8`, bitsandbytes `>=0.48`, huggingface-hub `>=1.0,<2.0`, rapidocr `>=3.4`, onnxruntime `>=1.20`, PyMuPDF `>=1.25`, requests `>=2.31`, Pillow `>=10,<13`, decorator `>=4.0.2,<5.0` và tqdm `>=4.66`. Torch/CUDA, NumPy, OpenCV và môi trường IPython đến từ môi trường chạy hoặc dependency bắc cầu. |
| 3 / 3 | Dòng 2–17 kiểm tra version của transformers, HF Hub, Pillow, decorator bằng `importlib.metadata` và `SpecifierSet`. |
| 5 / 5 | Dòng 1–12 import, Pillow bật đọc ảnh truncated và đặt `MAX_IMAGE_PIXELS=180_000_000`. Dòng 14–36 cấu hình job, ghi thư mục output và tính run signature. M retry failed, R giữ failed và chỉ xử lý index chưa có. |
| 7 / 7 | Dòng 1–3495 chứa literal CSV base64/zlib và checksum. Dòng 3497–3512 chọn CSV ngoài hoặc ghi lại CSV nhúng nếu thiếu/sai SHA. Đọc UTF-8 BOM, delimiter `;`, đúng thứ tự sáu field, giá trị thiếu thành chuỗi rỗng. `row_signature` 3514–3515 hash JSON serialize Unicode, sorted keys, 20 ký tự hex. Dòng 3517–3524 in thống kê và dữ liệu đầu dòng, dừng sớm nếu preview. |
| — / 9 | Dòng 5–10136 chứa literal checkpoint. Dòng 10137–10159 kiểm hash, dataset/run signature, index và row signature rồi merge với working JSONL. Dòng 10160–10167 yêu cầu ít nhất 4.015 index, viết lại theo index, flush/fsync và log. |
| 9 / 11 | Dòng 1–23 khởi tạo Qwen và processor, yêu cầu CUDA, in GPU và transformers. |
| 11 / 13 | Dòng 1–24 khởi tạo RapidOCR, tải YuNet nếu thiếu file hoặc dưới 100.000 byte, khởi tạo detector. Dòng 26–53 nạp 11 caption, CLIP CPU, chuẩn hóa embedding text, log trạng thái helper. |
| 13 / 15 | `get_session` 3–8, `split_urls` 10–11, `fetch_bytes` 13–39, `image_to_rgb` 41–51, `bytes_to_images` 53–73, `load_row_artworks` 75–98. |
| 15 / 17 | Prompt 1–9, `image_key` 11–12, `get_ocr_text` 14–25, `get_face_count` 27–36, `get_clip_results` 38–53, `json_from_qwen` 55–65, `qwen_inference` 67–86, cache 88, `classify_one_image` 90–134, `combine_row` 136–193. |
| 17 / 19 | Dòng 1–42 schema, restore kết quả và cache. Dòng 43–48 tên output. `export_rows` 50–80, `checkpoint_record` 82–88. Dòng 90–91 in restore và xuất snapshot ban đầu. |
| 19 / 21 | M19:1–34 chọn pending, prefetch, gọi `combine_row`, ghi checkpoint và xuất. R21:1–16 thêm bộ đếm và `_count_label` 9–12. R21:18–62 tính elapsed/ETA theo attempt, log index, provider, trạng thái, nhãn, checkpoint đã sync. R21:64–78 log export định kỳ và tổng kết. |
| 21 / 23 | Dòng 1–7 xuất lại và assert conservation trong phạm vi processed/target. Dòng 8–20 tạo FileLink và ZIP toàn bộ thư mục output. |

## Mô hình và media

- **Cấu hình mặc định** (`M5:11–35`). `INPUT_CSV=None`, `MAX_ROWS=None`, `PREVIEW_ONLY=False`, pipeline `personalized-fixed-multivision-v1.2`. Output `/kaggle/working/product_classifier` nếu có thư mục Kaggle working, nếu không dùng `./product_classifier`. 4 download worker, batch prefetch 8 dòng, xuất snapshot mỗi 20 attempt. Timeout kết nối/đọc 10/35 giây, 3 lần thử, cap 30 MiB mỗi phản hồi, tối đa 5 trang PDF, cạnh ảnh 1400, cạnh Qwen 768, confidence review dưới 0,76.
- **Qwen** (`M9:4–23`). `Qwen/Qwen3.5-4B`, `AutoProcessor` min/max pixels `224²/768²`, `AutoModelForImageTextToText` ánh xạ toàn model tới GPU 0, NF4 4-bit, double quant, compute/model dtype float16, SDPA, `low_cpu_mem_usage=True`, `eval()`. Không pin revision.
- **RapidOCR và YuNet** (`M11:5–24`, `M15:14–36`). RapidOCR dùng mặc định, nhận RGB array. Đọc `ret.txts` hoặc tuple, nối ` | `, cắt 1.700 ký tự. Khi thiếu OCR trả chuỗi rỗng, lỗi từng ảnh trả `[OCR_ERROR]` kèm lỗi tối đa 120 ký tự. YuNet dùng `face_detection_yunet_2023mar.onnx`, fetch công khai timeout 90 giây nếu cần, không xác minh checksum. Detector khởi tạo 320×320, score 0,84, NMS 0,30, top_k 5000. Mỗi ảnh thu về cạnh tối đa 1000, chuyển RGB thành BGR, set kích thước thực, đếm box. Thiếu helper hoặc lỗi trả -1. Không nhận diện danh tính.
- **CLIP** (`M11:26–51`, `M15:38–53`). `openai/clip-vit-base-patch32` ở CPU, eval. Text và image embedding dùng `pooler_output` nếu có, sau đó L2 normalize. Nhân ma trận lấy cosine, làm tròn score từng caption đến 4 chữ số, chọn max theo thứ tự caption khi hòa. Margin là max ba nhóm photo person trừ max năm nhóm artwork, làm tròn 4 chữ số. `photo_no_person`, `typography`, `product_mockup` chỉ tham gia top scene. Thiếu CLIP trả `({}, "unavailable", 0.0)`, lỗi trả top bắt đầu với `error:` và margin 0. Tất cả điểm có trong return của helper. `classify_one_image` chỉ lưu top và margin.

Caption gốc theo thứ tự `M11:27–39` và `R13:27–39`.

| Key | Caption |
|---|---|
| `photo_real_person` | A photograph of a real person with a visible human face or body |
| `photo_portrait` | A studio photographic portrait of a real human face |
| `photo_group` | A real photograph of family members, friends, or people |
| `illustration_person` | A drawing or cartoon illustration of a person, not a photograph |
| `painted_person` | A painted fine art portrait of a person on canvas |
| `tarot` | A tarot card with symbolic illustrated figures |
| `religious` | Religious artwork showing Jesus Christ, Virgin Mary or saints |
| `landscape_art` | A painted landscape with small illustrated people |
| `photo_no_person` | A real photograph of nature or objects with no people |
| `typography` | A graphic design with typography, symbols and decorative patterns |
| `product_mockup` | An advertising product mockup with someone modeling a t-shirt |

- **Download** (`M13:3–39`). Một Requests session per thread, đặt User-Agent và Accept. Split `|`, trim, giữ thứ tự khi dedup trong dòng. Chấp nhận HTTP(S), thay `dl=0` thành `dl=1` khi chuỗi URL chứa `dropbox.com`. Cho redirect, stream block 128 KiB, loại response rỗng và dừng khi vượt 30 MiB. Mã 401/403/404/410 đi vào nhánh `ValueError`. Điều kiện break là chuỗi lỗi chứa `HTTP 40`, nên 410 vẫn retry. Retry có backoff khoảng 1,5 rồi 3 giây cộng jitter dưới 0,2 giây. Không có HTTP auth riêng trong hàm. Chuỗi lỗi và chi tiết ảnh có thể giữ thông tin URL. Cache ảnh không ngăn tải lại URL.
- **Decode** (`M13:41–73`). PDF qua magic `%PDF-` hoặc MIME, PyMuPDF, từ chối PDF mã hóa và không có trang. Render tối đa năm trang đầu theo scale `min(2, 1400/max(width,height,1))`, RGB, không alpha, page number one-based. Ảnh thường qua Pillow. Cả hai đi qua EXIF transpose, composite alpha lên nền trắng cho RGBA/LA hoặc P có transparency, về RGB rồi Lanczos cạnh tối đa 1400, giữ tỷ lệ. Đọc ảnh thường từ frame đầu theo luồng `Image.open` mặc định.
- **Fallback** (`M13:75–98`). Thử mọi design đã dedup theo thứ tự, giữ page theo thứ tự trong mỗi design. Ghi lỗi theo design và flag PDF truncated dưới dạng chuỗi lỗi. Thử thumbnail chỉ khi không có ảnh/trang design giải mã thành công. Thiết kế đã decode nhưng Qwen lỗi toàn bộ sẽ không kích hoạt thumbnail. Crop vùng artwork của mockup chỉ là chỉ dẫn prompt.

## Prompt và quyết định V1

System prompt nguyên văn sau `.strip()` ở `M15:1–9` và `R17:1–9`. SHA-256 nội dung UTF-8, không có newline cuối là `ba03bae8115fd1bc3f00ee1615cee87c2b773f460be3bd256055de29b807fbe4`.

```text
You are classifying PRINTABLE ARTWORK, NOT the underlying physical product. Respond with ONE valid JSON object only; no markdown.
Classes: personalized vs fixed.
PERSONALIZED when (A) the ARTWORK contains a real PHOTOGRAPH of an actual human person (even if only body, no visible face), OR (B) it displays a specific PERSONAL NAME of a human individual, e.g. 'Emma', 'John Smith', 'Olivia & James' as custom/personalized text.
FIXED otherwise. Critical exceptions: hand-drawn people, cartoons/anime, stylized/painted portraits, people in landscape PAINTINGS, tarot card figures, and religious iconography such as painted Jesus Christ, Virgin Mary, saints, angels or Bible names/verses are FIXED, even if faces look realistic or religious names appear. Generic 'Mom', 'Dad', 'Teacher', 'Your Name', 'Enter Name', templates/placeholders and product titles are NOT proof of a specific name. If a photograph contains REAL PEOPLE during a religious event, rule A still applies. Photorealistic digital paintings or AI generated characters that aren't actual photos are FIXED if ascertainable; if unclear mark uncertain.
Mockup issue: when only product thumbnail is supplied, ignore real people modeling/holding the merchandise. Inspect the printed area/design, not background or model.
Metadata product title is unreliable evidence; NEVER classify based only on 'Photo', 'Custom', 'Personalized', 'Name', etc in title. OCR may be imperfect and face detector sees painted faces too. Judge photograph-vs-art carefully. CLIP scores are hints, not proof. Do not infer any person's identity from a face.
Return: {"label":"personalized"|"fixed"|"uncertain", "confidence":0.0-1.0, "real_human_photo":true|false, "personal_name_in_artwork":true|false, "exception":"none"|"illustration"|"tarot"|"religious_art"|"landscape_art"|"mockup_person"|"placeholder"|"unclear", "visible_personal_names":[], "reason":"brief, concrete visual evidence"}.
```

Template chính xác của user metadata ở `M15:70–77`. Ảnh đứng trước đoạn text trong danh sách user content.

```python
title=row.get("title", "")[:180]
meta=(f"Product metadata (CONTEXT ONLY, NOT proof): title={title!r}, type={row.get('product_type','')[:90]!r}. "
      f"Artwork source={'THUMBNAIL PRODUCT MOCKUP' if is_thumbnail else 'RAW DESIGN'}. "
      f"OCR text={ocr_text[:900]!r}. Face detector boxes={face_count}. "
      f"CLIP top scene={clip_top}, photographic-vs-painted-person score margin={clip_delta}. "
      "Analyze this artwork. Output JSON only.")
```

1. `M15:55–86` — Lanczos resize ảnh Qwen, chat template tokenize/add-generation-prompt, `enable_thinking=False`, tensors PT lên `cuda:0`. Generate greedy `do_sample=False`, tối đa 220 token, pad dùng tokenizer EOS. Cắt phần token prompt rồi decode bỏ special tokens, giữ tokenization spaces. Parser bỏ cặp `<think>…</think>`, dùng regex lấy cặp brace đầu tiên non-greedy, JSON parse rồi lọc ba nhãn, ép confidence thành float và clamp [0, 1]. JSON lồng hoặc brace trong chuỗi có thể bị cắt. Có nhãn hợp lệ nhưng thiếu field khác vẫn có thể được chấp nhận.
2. `M15:90–134` — Cache theo SHA-256 của `str(img.size) + "|"` nối với byte RGB chuẩn hóa. Cache hit chỉ thay source, URL, page và flag hit. Miss gọi OCR, YuNet, CLIP, rồi Qwen. CUDA OOM mới gọi `empty_cache()` và thử một lần với cạnh 512, giữ processor gốc. Lỗi hoặc parser trả null tạo detail `uncertain`, confidence 0, có error. Lỗi JSON có thể sao một phần output vào error. Không cache detail có error. Các field boolean từ model dùng `bool(...)`, nên chuỗi khác rỗng có thể thành true. Lưu reason tối đa 600 ký tự.
3. `M15:136–163` — Không có artwork thì failed, nhãn rỗng. Duyệt artwork theo thứ tự đã nạp, dừng inference ở `personalized` đầu tiên. Nếu tất cả detail có lỗi thì failed, nhãn rỗng. Có ít nhất một detail không lỗi mới đi tiếp.
4. `M15:164–175` — `personalized` đầu tiên ưu tiên. Nếu có `uncertain`, provisional PER khi bất kỳ detail `uncertain` nào có `face_count > 0` và margin `> 0.03`, còn lại provisional FIX. Lấy detail `uncertain` confidence thấp nhất làm lý do kể cả khi detail ấy có lỗi hoặc khác detail kích hoạt PER. Với toàn FIX, chọn confidence thấp nhất. Python chọn detail đầu tiên nếu confidence hòa.
5. `M15:176–193` — Review khi có uncertain, lỗi media, thumbnail, xung đột FIX/ảnh người/tên với exception `none` hoặc `unclear`, confidence dưới 0,76, helper chưa khởi tạo hoặc detail có error. Lỗi nội bộ của helper đã khởi tạo có thể thiếu cờ review. Kết quả giữ details và hợp nhất errors. Confidence làm tròn ba chữ số, đếm mặt không âm, nối OCR giới hạn 2.200 và stringify danh sách tên. `review_required` là metadata có thể đi cùng PER/FIX.

Fixture tái hiện FIX hợp lệ + Qwen lỗi có mặt và margin 0,0301 → PER confidence 0 và review. Margin đúng 0,03 trả FIX. Hai tình huống vi phạm kỳ vọng V2 về cô lập lỗi media nhưng là hành vi cần giữ trong V1 parity.

## Checkpoint, thứ tự và exports

- Dataset SHA-256 `60c7de98789413a5ac69a20ecfe78ba0c22682fa31a36bc723ad45865309f4fe`. CSV nhúng giống byte-for-byte CSV root. Run signature `3239b5574d794880` là 16 hex đầu SHA-256 của chuỗi nối pipeline version, Qwen ID, CLIP ID và PDF cap dạng chuỗi. Không bao gồm prompt, helper revision, preprocessing ngoài page cap hay flags retry.
- R9 giải mã **6.695.258 byte** JSONL có SHA-256 `4bab1309d202639fd803ae8a8e5b03cdaa9cb985063a6766e46b963dedf17997`. Mỗi bản ghi có index nguyên trong phạm vi, dataset/run signature và row signature khớp tính lại. Có **4.015 index khác nhau** gồm 336 PER, 2.987 FIX, 692 failed nhãn rỗng. **394 index vắng mặt** chính xác là index 4014 và dải 4016–4408. Index 4015 đã có. Checkpoint nhúng có 1.318 bước giảm index liên tiếp, phù hợp với xử lý theo thứ tự future hoàn thành. `R5:31` loại 692 failed khỏi pending khi chỉ có checkpoint nhúng. Working JSONL/Kaggle Input hợp lệ có thể làm thay đổi pending thực tế.
- `R9:10141–10165` duyệt checkpoint nhúng trước Working. Giữ kết quả đầu tiên, chỉ thay failed bằng classified và ghi lại theo index. Ghi trực tiếp file đích có fsync, cửa sổ crash khi rewrite vẫn tồn tại. Sau đó `M17:5–42`/`R19:5–42` duyệt Working rồi Kaggle Input đã sort, bỏ trùng path, bỏ dòng parse/signature lỗi. Row giữ kết quả đầu hoặc nâng failed thành classified. Cache dựng lại riêng từ detail không lỗi của **mọi bản ghi hợp lệ đã đọc**. Vì cache dùng last-write còn row dùng first-wins có điều kiện, thứ tự khôi phục có thể thay đổi giá trị ở lần cache hit kế tiếp. Từ checkpoint nhúng có 3.905 image key đủ điều kiện dựng cache.
- `M19:6–34`/`R21:20–78` submit tối đa 8 dòng mỗi batch cho 4 worker, mỗi dòng tải tuần tự các design. Main thread inference tuần tự theo `as_completed`. Batch kế tiếp đợi batch trước, ảnh đã decode có thể nằm trong future và biến tạm tới cuối batch. Mỗi record append JSONL và fsync trước cập nhật map. Ngoại lệ khi fetch/combine được chuyển thành technical failed. Lỗi ghi checkpoint nằm ngoài nhánh bắt theo dòng và có thể dừng loop. Resume đếm attempts sau khi ghi thành công, tính tốc độ gồm thời gian batch sau `run_start`.
- `M17:43–91` quét theo input index khi export, bỏ unseen, viết UTF-8 BOM `;` qua tệp tạm rồi `os.replace` từng CSV và summary. Snapshot nhiều tệp có thể lệch thế hệ khi ngắt giữa các lần replace. `needs_review.csv` lặp một phần PER/FIX. CSV core chứa trường gốc và extra fields, thiếu cột `row_index`; JSONL có index. ZIP `M21:15–20` gom cả thư mục output, có thể chứa root nhúng, checkpoint, model YuNet và artifacts khác trong thư mục. Cần giữ archive nội bộ.

## Bằng chứng chạy đã lưu

`D3` ghi transformers **5.20.2**, HF Hub **1.33.0**, Pillow **12.3.0**, decorator **4.4.2**. `D9` ghi **Tesla T4, 15,64 GB**, Qwen 4-bit loaded và duration cell 91,867 s. `D11` ghi OCR/YuNet/CLIP CPU hoạt động và duration cell 9,164 s. `D17` ghi 0 row/0 image cache đã restore. `D19` bắt đầu với 4.409 pending, có output đang chạy và 12 block stream chứa `DecompressionBombWarning`, status Papermill `running`, duration và end time để trống. `D21` vẫn pending. M và R không có execution count hay output. Nguồn không chứng minh tổng thời gian 43.212,5 s, Resume runtime, stage timing hay inference đã hoàn tất. Checkpoint cung cấp bằng chứng số bản ghi. Cần run log hoàn chỉnh để liên kết checkpoint với thời gian và phiên chạy.

## Final và benchmark

Final có **514 PER / 3.368 FIX / 527 failed**, bảo toàn 4.409 dòng với sáu trường gốc. Coverage **3.882/4.409 = 88,05%**. Failure groups có 404 (248), 403 (165), connect timeout (80), vượt 140 MB (21), 401 (5), non-HTTP (4), giới hạn pixel non-JPEG (2), không phải media (1) và `MODEL_UNCERTAIN` (1). Đây là mã ghi trong final. Ví dụ cap 140 MB khác cap 30 MiB của core.

| Kết quả ở checkpoint | Final PER | Final FIX | Final failed |
|---|---:|---:|---:|
| PER | 336 | 0 | 0 |
| FIX | 90 | 2.897 | 0 |
| Failed đã lưu | 12 | 153 | 527 |
| Chưa có bản ghi | 76 | 318 | 0 |

Final có metadata `needs_review_resolved`, `failed_recovered`, `final_round_recovered`, `qa_confirmed` và `qa_relabeled`. Bảng trên chỉ chứng minh kết quả đầu cuối theo index. Thiếu notebook, outputs và logs Postprocess/Recovery/Final QA để xác định từng bước biến đổi, thuật toán hoặc các count trung gian. Các số historical 373/3343/693, 506/3224/679 và 382 QA flags lấy từ tài liệu nền. C01 không xác minh các số lịch sử đó.

Scoring có **600** index duy nhất, 200 AI PER và 400 AI FIX trùng nhãn final. Lớp người chấm khớp `Blind_600`. Tái lập 10 strata AI V1 label × provider bằng count final và sample, đúng `Sampling`. Tính confusion matrix raw bằng số dòng và weighted bằng tổng `WEIGHT` từng ô. Tổng trọng số = 3.882. Coverage tính riêng theo final/root.

| Số đo | Raw 600 | Weighted |
|---|---:|---:|
| TP | 190 | 492,885692 |
| FP | 10 | 21,114308 |
| FN | 78 | 654,124881 |
| TN | 322 | 2.713,875119 |
| Accuracy | 85,33% | 82,61% |
| PER precision | 95,00% | 95,89% |
| PER recall | 70,90% | 42,97% |
| PER F1 | 81,20% | 59,35% |

Trọng số chỉ mô tả quần thể V1 có nhãn trong final. Đánh giá V2 paired cần cố định trọng số và báo coverage/abstention trên cohort đã đăng ký. Không suy rộng kết quả này sang 527 failed hoặc holdout độc lập.
