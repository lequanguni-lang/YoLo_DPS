# DSP AutoGrader - Hệ thống chấm bài tự động môn DSP

Hệ thống sử dụng AI (YOLO Classification) để so sánh ảnh bài thi sinh viên với ảnh chuẩn của giáo viên, từ đó tự động chấm điểm tương đồng.

## 🚀 Tính năng chính

- **YOLO Classification**: Nhận diện loại biểu đồ DSP (26 loại).
- **2-Image Comparison**: So sánh ảnh bài thi sinh viên vs ảnh chuẩn của giảng viên.
- **Scoring 3 tiêu chí**: Cấu trúc SSIM (40đ) + Pixel Match (30đ) + Histogram (30đ).
- **Anti-cheating**: Phát hiện ảnh trùng lặp bằng MD5 + pHash.
- **Mobile Responsive**: Giao diện tối ưu cho mobile.
- **Chấm hàng loạt**: Upload nhiều ảnh, chấm tự động cùng lúc.
- **Web Dashboard**: Giao diện React/Tailwind cho sinh viên và admin.
- **Quản lý lớp học**: Admin tạo lớp, upload ảnh chuẩn, quản lý sinh viên.
- **PDF Report**: Xuất báo cáo chi tiết.
- **Firebase/Firestore**: Xác thực người dùng + lưu trữ kết quả trên cloud.

## 📂 Cấu trúc dự án

```text
main.py              ← Entry point FastAPI
build.sh             ← Build script (Render deploy)
Procfile             ← Start command (Render deploy)
render.yaml          ← Render service config
requirements.txt     ← Python dependencies
backend/
  processor.py       ← YOLO inference + scoring logic
  utils.py           ← PDF report generator
  firebase_config.py ← Firebase/Firestore service
frontend/
  login.html         ← Trang đăng nhập sinh viên
  index.html         ← Dashboard sinh viên
  admin_login.html   ← Trang đăng nhập admin
  admin.html         ← Admin dashboard
  style.css          ← Dark theme CSS
models/
  best.pt            ← YOLO Classification model (26 classes)
database/
  schema.json        ← Cấu trúc dữ liệu mẫu
```

## 🛠️ Chạy local

1. Đảm bảo đã cài **Python 3.10+**.
2. Click đúp **`run_app.bat`** hoặc chạy thủ công:

```bash
pip install -r requirements.txt
python main.py
```

1. Truy cập `http://localhost:8080`

## ☁️ Deploy trên Render (Free)

Project đã có sẵn `render.yaml`, `Procfile`, `build.sh`.

1. Push code lên GitHub (nhánh `main`).
2. Vào [Render.com](https://render.com) → **New** → **Web Service** → chọn repo.
3. Cấu hình:
   - **Runtime:** Python 3
   - **Build Command:** `chmod +x build.sh && ./build.sh`
   - **Start Command:** `gunicorn main:app --workers 1 --worker-class uvicorn.workers.UvicornWorker --bind 0.0.0.0:$PORT --timeout 120`
4. Thêm Environment Variables:
   - `BASE_URL` = `https://<tên-service>.onrender.com`
   - `FIREBASE_CREDENTIALS` = nội dung JSON service account key
5. Deploy → đợi **Live** ✅

## 📝 API Endpoints

| Method   | Endpoint                | Mô tả                          |
|----------|-------------------------|---------------------------------|
| `POST`   | `/auth/register`        | Đăng ký tài khoản SV           |
| `POST`   | `/auth/login`           | Đăng nhập                      |
| `POST`   | `/grade`                | Chấm điểm 1 bài                |
| `POST`   | `/grade-batch`          | Chấm điểm hàng loạt            |
| `GET`    | `/student/submissions`  | Lịch sử chấm điểm của SV       |
| `GET`    | `/admin/submissions`    | Tất cả bài nộp (Admin)         |
| `GET`    | `/admin/export-csv`     | Xuất bảng điểm CSV             |
| `GET`    | `/admin/cheating`       | DS bài nộp gian lận            |
| `POST`   | `/admin/check-duplicates`| Quét trùng lặp theo lớp       |
| `POST`   | `/generate-report`      | Tạo báo cáo PDF                |
| `GET`    | `/docs`                 | Swagger API Documentation       |

## 🏷️ Model Classes (26 loại biểu đồ DSP)

**Gốc:** `crosscorrelation` · `discrete_signal` · `fft_magnitude` · `fourier_series` · `freq_spectrum` · `impulse_response` · `pole_zero` · `step_response` · `window_freq_response` · `window_function`

**Mở rộng:** `autocorrelation` · `convolution` · `bode_plot` · `spectrogram` · `z_transform` · `nyquist_plot` · `phase_response` · `magnitude_response` · `dft_spectrum` · `idft_signal` · `lowpass_filter` · `highpass_filter` · `bandpass_filter` · `notch_filter` · `fir_coefficients` · `iir_coefficients`

## 🔧 Tech Stack

- **Backend:** FastAPI + Gunicorn + Uvicorn
- **AI/ML:** Ultralytics YOLOv8 (Classification) + OpenCV
- **Database:** Firebase Firestore
- **Frontend:** React (CDN) + TailwindCSS
- **Deploy:** Render.com (Free tier)

---

**DSP AutoGrader** — YOLO Classification (26 DSP charts) + SSIM/NCC/Histogram + Anti-cheating
