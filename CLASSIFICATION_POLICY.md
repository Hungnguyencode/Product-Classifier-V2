# CLASSIFICATION POLICY — V1 frozen / V2 approved direction
## Quy tắc nghiệp vụ
PER: ảnh người thật mang tính cá nhân trong artwork (kể cả không thấy mặt); tên riêng/họ gia đình/tên người nhận cụ thể/thông tin cá nhân hóa rõ. Không cần đồng thời có ảnh người và tên. Tranh minh họa có tên cá nhân vẫn có thể PER. Tên đã in không mất tính cá nhân hóa. FIX: art thương mại, họa tiết, typography chung, tranh phong cảnh, tarot/tôn giáo hoặc fan art cố định nếu bằng chứng phù hợp. Ảnh người thật trong sự kiện tôn giáo vẫn có thể PER. Không suy đoán danh tính hoặc nhân vật công chúng chỉ từ tên hay mặt. Không dùng title, placeholder, face detection hoặc CLIP làm bằng chứng duy nhất. Thumbnail: chỉ xét vùng artwork, bỏ người mẫu/nền mockup.

## Rules style V2 được leader xác nhận theo master context
| Style | Hướng |
|---|---|
| Ảnh điện thoại, đời thường tự nhiên | Nghiêng PER nếu cá nhân |
| Người/thú cưng tách nền | Nghiêng PER nếu ghép theo yêu cầu |
| Collage kỷ niệm | Nghiêng PER |
| Cùng template, thay tên/chủ thể | Nghiêng mạnh PER |
| Đồ họa thương mại đồng nhất/họa tiết lặp | Nghiêng FIX |
| Phong cảnh/thiên văn | Nghiêng FIX |
| Xe, nhà, đồ vật riêng | Cần thêm bằng chứng |
Không mặc định ảnh tả thực/động vật là PER, artwork phức tạp là FIX. Tất cả chỉ là tín hiệu ngữ cảnh, không là score threshold mới. Cross-product embedding chưa triển khai.

## Thứ tự xử lý đề xuất — cần PO duyệt trước code V2
1. Kiểm tra media hợp lệ và tách artwork khỏi mockup. Nếu không có kết quả suy luận hợp lệ: failed kỹ thuật, label rỗng.
2. Xem bằng chứng cá nhân cụ thể và ngữ cảnh. Ngoại lệ art chung không tự động phủ định dấu hiệu cá nhân hóa độc lập.
3. Xem bằng chứng commercial/fan art cố định, không suy đoán public figure. Nếu không có dấu hiệu cá nhân hóa đủ, chọn FIX; với trường hợp nhập nhằng vẫn PER/FIX và lưu evidence/confidence. Chính sách tie-break cụ thể phải duyệt qua case tests, chưa hardcode.
4. Ở cấp sản phẩm, giữ quy tắc any valid PER ưu tiên; xác định rõ hành vi partial media lỗi và review flag; không dùng review làm nhãn thứ ba.

## V1 parity khác V2 policy
Notebook cell 15 (Resume cell 17) là nguồn V1: prompt có ngoại lệ illustration/tarot/religious, internal uncertain; combine_row dùng face_count >0 và CLIP photo-art margin >0.03 khi uncertain; nếu không thì FIX. Giữ nguyên hành vi trong chế độ V1 parity kể cả corner cases; báo riêng mismatch/bug. V2 có thể thay đổi sau gate, không bắt buộc V1 trả đúng policy V2. Final QA cũ yêu editable evidence/placeholder bị cấm; không auto-relabel PER vì QA bất đồng. Không hardcode 514/132 hay số lượng bất kỳ.

## Case nghiệm thu (synthetic/được cấp quyền, không phải kết quả AI)
- Tên cá nhân trên artwork hoàn chỉnh, minh họa custom có tên, ảnh gia đình không thấy mặt: PER.
- Typography chung, tarot không dữ kiện riêng, người mẫu trên mockup nhưng artwork generic: FIX.
- Poster thể thao thương mại có bằng chứng cố định: FIX; chân dung custom sports có tên/ngữ cảnh cá nhân: PER.
- Ảnh pet stock vs pet cá nhân, ảnh xe/nhà, tranh realistic có tên mơ hồ: PO phân xử qua evidence trước khi chốt test oracle.
- Nhiều ảnh FIX + một PER: PER; toàn ảnh lỗi: failed rỗng; ảnh lỗi xen ảnh hợp lệ: nhãn hợp lệ và metadata lỗi.
Các fixture là kỳ vọng policy, không phải phép đo model. FN78 chỉ để phân tích phát triển, không dùng làm independent test.

## RC.27: `v2-rc27-qa-refined-3` (Experiment C), policy hiện hành của V2
Nguyên văn nằm trong `policy_v2.SYSTEM_PROMPT` (SHA256 `5c304bc3…f0d8`, khóa bằng `tests/parity/test_policy_rc27.py`). Tiêu chí nghiệp vụ: FIX là artwork làm sẵn, bán nguyên trạng cho nhiều người (gồm athlete/celebrity merch, fan art); PER có nội dung làm riêng cho một khách. Tên hoặc số nằm trong bố cục merchandise công khai không tự thành PER. Điều này thay cho quy tắc "tên riêng luôn là PER" ở trên, vốn của RC.26 trở về trước. Cờ rà soát và trần confidence (`classifier_v2.hard_case`) không đổi nhãn. FAILED không có nhãn.

### Làm rõ ranh giới athlete merchandise (PO, 10/12/2026)
Không đổi policy C. Thiết kế hình vận động viên kèm tên và số áo, bán nguyên trạng cho nhiều người (ví dụ 7 dòng Key Fob trong mẫu nghiệm thu) là **FIX**. Quyết định theo **nội dung thiết kế**, không theo loại sản phẩm: Key Fob hay sản phẩm khác có nội dung làm riêng cho khách vẫn là **PER**. Không được thêm quy tắc theo `product_type`, `title`, `provider`, `row_index` hoặc URL; nhãn do mô hình tự phân tích.

