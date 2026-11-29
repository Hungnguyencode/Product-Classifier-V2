# R03 G5-A · Mốc vận hành đã xác minh

Baseline được chấp nhận là `4d4c65ecc252fa20af56209a61ad0111fc993e3b`. Job Modal `81b0f968f81348ac` dùng Tesla T4. Operator xác nhận ứng dụng đi từ PARTIAL 2/4 qua restart và resume tới COMPLETED 4/4.

Verifier C05 chạy lại ở chế độ đọc trước R03-UX-01. Hai lượt khớp fingerprint, checkpoint cha và hai bản ghi đã commit. Kết quả đủ bốn index, 2 PER, 2 FIX và 0 FAILED. SHA-256 của Personalized.csv, Fixed.csv, Failed.csv, Combined.csv và Combined.xlsx khớp báo cáo trước đó. Bản gốc và các artifact vẫn ở thư mục private.

**G5-A vận hành Modal đạt.** Mở file trong Microsoft Excel native vẫn chờ operator xác nhận. G5-B và G6 vẫn mở. [Quy trình đối chiếu](R03_GPU_02_MODAL.md)
