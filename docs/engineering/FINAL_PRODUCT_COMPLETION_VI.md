# Product Classifier V2 · Bàn giao RC.15

## Kết luận

RC.15 triển khai xử lý nền, giảm overhead giữa các chặng và Recovery tự động. Phần kiểm thử local đạt. Nghiệm thu GPU live, chi phí thực, nghiệm thu trên workspace công ty và vòng cài/gỡ đầy đủ trên máy sạch còn mở. Duy trì rà soát thủ công PER, FIX và FAILED trong pilot.

## Bằng chứng RC.14

Đối chiếu trực tiếp 186 ZIP của phiên 4.409 dòng với ba CSV V1 Final theo row index. RC.14 có 185 PARTIAL, 1 COMPLETED, tổng 572 PER, 3.021 FIX, 816 FAILED, coverage 81,49%. Trung vị 22 dòng, 138,38 giây worker và 15,41 giây khởi tạo mỗi lượt. Tổng worker 430 phút 1 giây, gồm 45 phút 53 giây thiết lập của engine. Con số 7,85 USD là thay đổi số dư do PO quan sát, chưa có hóa đơn riêng của job.

Trong mã RC.14, deadline xử lý được áp dụng lại sau mỗi lần khởi tạo. Mỗi lượt gửi lại input và checkpoint, tạo lại worker engine, rồi xuất ZIP toàn checkpoint. Số liệu đã lưu chỉ tách được thời gian engine và thiết lập. Chưa có phân bổ riêng toàn bộ thời gian xếp hàng, truyền tệp, xác minh model, tải media, xuất tệp hay chi phí.

V1 có 527 FAILED và tất cả 527 vẫn FAILED trong RC.14. Có 289 dòng từng thành công ở V1 nhưng FAILED ở RC.14. Trong 816 dòng thất bại, 800 có `MEDIA_ERROR` và `NO_DECODABLE_MEDIA`. Số lỗi mww tăng từ 253 lên 482. CSV V1 có 144 dòng mang marker `final_round_recovered` còn hiển thị và 14 mang `failed_recovered`. Tương ứng 138 và 5 dòng thất bại lại. Hai notebook gốc có tải lại media và thumbnail fallback. Mã, đầu ra trung gian và log riêng của Postprocessing/Final Recovery không có trong nguồn local đã kiểm, nên chưa xác minh được đúng các mẫu số 166 và 152 của reviewer hay phương pháp Final Recovery riêng cho mww.

## Thay đổi vận hành

- Một Start sinh một job logic. SDK Modal 1.6.4 dùng `Function.spawn` cho worker T4 tối đa một container trên deployment. Sau khi Modal nhận call, worker tự chạy các chặng, thực hiện Recovery và xuất tệp. Input chỉ tải lên một lần. Volume và Dict hiện có giữ checkpoint, claim và receipt. Mất phản hồi sau khi gửi được đối soát theo claim/receipt. Nếu không xác định được lần gửi đã đến Modal, phiên giữ UNKNOWN để tránh GPU call trùng.
- Một lần nạp model cho nhiều chặng trong cùng container, mỗi chặng tối đa 120 giây xử lý hoặc 256 dòng. SQLite ghi giao dịch theo dòng, snapshot kiểm tra và đồng bộ định kỳ 60 giây khi có tiến độ, rồi chốt cuối chặng. Sau container replacement, worker bỏ qua dòng đã vào checkpoint bền vững. Dòng đang xử lý chưa vào snapshot có thể chạy lại. Chỉ xuất năm tệp khi xong trên Modal. Local vẫn dùng hợp đồng 14/16 cột và checkpoint đã xác minh.
- Tạm dừng, hết quyền, lỗi dứt điểm và hết ngân sách thời gian giữ checkpoint gần nhất. Yêu cầu dừng có thể chờ chặng hiện tại và các tải đang dở. Job giữ đúng workspace/deployment/host scope và hạn quyền. Worker kiểm lại scope qua CPU định kỳ và chưa mở rộng allowlist. Trần logic mặc định 8 giờ, dùng cùng lớp T4, tối đa bốn lần thực thi worker được ghi nhận. Có thể giảm trần bằng cấu hình phía server `C05_MODAL_BACKGROUND_MAX_SECONDS` khi admin được phép. Đây là giới hạn thời gian ứng dụng, có khoảng drain và không thay thế giới hạn chi tiêu của Modal.
- Recovery tự động thử lại một lần cho tham chiếu gặp timeout, DNS tạm thời, đứt kết nối hoặc HTTP 500/502/503/504. Thiết kế/thumbnail đi qua đúng trình tải và guard cũ. Các nguồn bị từ chối, 404/410, 429, redirect bị chặn và dữ liệu không hợp lệ không được chọn để retry tự động. Dòng thành công giữ nguyên. Kết quả Recovery được tạo bằng V2 và ghép theo row index từ snapshot. Kết quả ban đầu được lưu riêng nếu có Recovery.

## Phiên RC.14 đã hoàn thành

Đã xác minh lại SHA-256 trước và sau khi chuẩn bị danh sách, giữ nguyên job.json, input.json và ZIP cuối. 711 dòng có lỗi media và một tham chiếu HTTPS thuộc scope gốc. RC.14 chỉ lưu mã chung nên danh sách này là ứng viên cho phép thử có giới hạn, chưa biết lỗi nào tạm thời. Mẫu pilot sáu dòng mww được chọn trước, ưu tiên marker Recovery lịch sử. Các tệp nằm trong `runtime/final-completion-private/rc14-derived` và `runtime/final-completion-private/rc14-pilot-6`. Chỉ khi có kết quả V2 được xác minh mới ghép kết quả vào thư mục dẫn xuất mới bằng `verification.r03.derived_recovery`. Giữ nguyên 3.593 kết quả thành công, 816 kết quả FAILED gốc và đủ 4.409 định danh dòng. Số dòng thật đã khôi phục ở đợt này bằng 0 do chưa chạy live.

## Bước nghiệm thu live cần PO duyệt

Duyệt một lần cho **workspace `van21727/main`, app `pc-c05-r03-v1`**, tuỳ chọn triển khai bản RC.15 sau khi đối soát workspace, lịch sử và các lượt còn hoạt động hoặc chưa rõ. Giữ nguyên cache, Volume, Dict, Secret, scope, dữ liệu và kết quả v5. Nếu không xác minh được phạm vi server hoặc media, dừng để PO/IT xác nhận đúng điều kiện.

- So sánh cùng sáu dòng cố định của `runtime/final-completion-private/rc14-pilot-6/candidates.csv` dưới v5 trước khi cập nhật và RC.15 sau cập nhật. Giữ nguyên SHA đầu vào và hai bản xuất riêng. Mẫu là dữ liệu thật đã lưu cục bộ và cần PO duyệt truyền lại đúng sáu dòng. Chạy thêm tối đa sáu dòng tổng hợp trong kit C07 nếu có endpoint HTTPS do IT kiểm soát được duyệt. Dùng ảnh C07 có sẵn cùng một nguồn trả 503 lần đầu rồi 200 và một nguồn 403 cố định. Ca đối chứng 503 cần chuẩn bị lại trạng thái endpoint ở mỗi arm. Đối chiếu request log không chứa query hoặc token.
- Tối đa bốn job nhỏ, tối đa 24 dòng gửi tính theo lần chạy, một T4 tại một thời điểm. Dự kiến 12 phút compute cho cả đợt, khoảng 0,15 USD theo đơn giá niêm yết và cấu hình đang dùng. Xin trần 1 USD, không thay billing. Tạm dừng sau hai dòng ở một ca để kiểm Resume. Chấp thuận rõ việc cập nhật code worker, chạy các call thử và giữ hiện vật trong thời hạn được duyệt. Việc tăng quyền nguồn hoặc cập nhật Secret cần PO duyệt cụ thể nếu phát sinh.
- Với ca tự động, đợi ứng dụng báo Modal đã nhận, thoát executable, tắt mạng local và đối chiếu tiến độ trên Dashboard từ thiết bị được phép. Mở lại ứng dụng, kết nối cùng hồ sơ, mở phiên cũ, tải năm tệp. Đối chiếu thời gian Start, gửi xong, worker nhận, model init, worker hoàn tất, tải về, số lượt và chi phí từ Usage. Kiểm PER/FIX thành công từng dòng giữa hai arm. Báo Recovery tách khỏi chênh lệch do nguồn ảnh thay đổi. Chỉ xét Recovery toàn phần sau khi PO xem mẫu và cấp phép mới.

## Kiểm thử offline

`python -X utf8 -m pytest -q tests -ra --tb=short` đạt 346, không lỗi hay bỏ qua. `node --test tests/ui/*.cjs` đạt 13, không lỗi hay bỏ qua. Notebook C06 giữ nguyên bytes, kiểm tái tạo đạt sau khi đưa chức năng checkpoint ra ngoài engine đã đóng băng.

Nhóm test mới kiểm mất phản hồi, gửi trùng, container replacement, pause giữa các giai đoạn, giới hạn quyền, bảo toàn dòng và đối soát resume. Trên cùng bốn dòng tổng hợp offline có 4/4 record khớp, hai lượt/mô hình được giả lập ở luồng cũ và một ở luồng mới, lần kiểm ghi 1,043 giây và 0,605 giây. Đây là so sánh điều phối offline. Test dẫn xuất độc lập thay một FAILED tổng hợp bằng kết quả giả lập, giữ SHA ZIP cũ và tạo năm tệp. Benchmark thật và chi phí cải thiện chưa đo.

Ca khối lượng dùng 4.409 dòng tổng hợp, 32 chặng trong một call giả lập, một lần nạp runtime giả lập, 42,23 giây. Có 3.968 FIX và 441 FAILED tổng hợp, nhãn FAILED rỗng, đủ năm tệp và đủ 4.409 row index duy nhất. Đối chiếu Root CSV cục bộ xác nhận sáu trường ở toàn bộ 4.409 dòng khớp snapshot RC.14. Dữ liệu riêng giữ ở máy local.

## Kiểm chứng gói Windows

Bản phát hành nội bộ ở `runtime/r04-dist/0.4.0-rc.15`. Build source `bcbdefc90e12698fdb62bd88cfe965efe673dbff`, Windows x64 0.4.0.15, chưa ký số. Đã xác minh 1.124 tệp trong Portable, gồm 31 tệp nguồn/asset đối chiếu byte với Git. Gói phân phối không chứa dữ liệu thật, hồ sơ, credential, model hay checkpoint.

Frozen self-check và browser đạt. Đã kiểm hai chế độ, dữ liệu/histories Demo, chọn worksheet/khoảng dòng, Dark/Light sau reload, năm bản xuất, không dùng credential môi trường và giữ trạng thái tạm dừng qua restart. Setup từ chối ghi vào thư mục không thuộc ứng dụng, từ chối khi ứng dụng đang chạy và giữ nguyên đăng ký RC.14 hiện có, shortcut và hồ sơ. Vòng cài, nâng cấp và gỡ đầy đủ cần tài khoản Windows thử riêng hoặc máy sạch.

Bản đóng gói đầu được giữ riêng vì tài liệu được thêm trong lúc build khiến cờ provenance báo cây nguồn bẩn. Bản bàn giao duy nhất được build lại từ commit sạch. Khi kiểm browser, lần đầu harness đọc theme trước khi trang tải xong. Sau khi chờ theme khởi tạo, cùng executable vượt qua phép kiểm Light/Dark và reload.
