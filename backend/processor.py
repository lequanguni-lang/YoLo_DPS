import cv2
import numpy as np
import os
import hashlib


# ═══════════════════════════════════════════════════════════════════════════════
# Danh sách 26 loại biểu đồ DSP mà model đã được train
# ═══════════════════════════════════════════════════════════════════════════════
DSP_CLASSES = [
    # Nhóm 1: Biểu đồ cơ bản
    'crosscorrelation', 'discrete_signal', 'fft_magnitude', 'fourier_series',
    'freq_spectrum', 'impulse_response', 'pole_zero', 'step_response',
    'window_freq_response', 'window_function',
    # Nhóm 2: Biểu đồ nâng cao
    'autocorrelation', 'convolution', 'bode_plot', 'spectrogram',
    'z_transform', 'nyquist_plot', 'phase_response', 'magnitude_response',
    'dft_spectrum', 'idft_signal', 'lowpass_filter', 'highpass_filter',
    'bandpass_filter', 'notch_filter', 'fir_coefficients', 'iir_coefficients',
]


class DSPProcessor:
    def __init__(self, model_path):
        """Khởi tạo model YOLO (lazy import để tiết kiệm RAM khi startup)."""
        from ultralytics import YOLO
        self.model = YOLO(model_path)
        # Tự động lấy class names từ model (không hardcode)
        self.classes = list(self.model.names.values())
        # Xác nhận danh sách class hỗ trợ
        self.supported_classes = list(set(self.classes + [c for c in DSP_CLASSES if c in self.classes]))
        print(f"[DSPProcessor] Model classes ({len(self.classes)}): {self.classes}")
        if len(self.classes) != 26:
            print(f"[DSPProcessor] WARNING: Expected 26 classes, got {len(self.classes)}")

    # ─────────────────────────────────────────────────────────────────────────
    # CORE: Phân tích và Chấm điểm chính
    # ─────────────────────────────────────────────────────────────────────────

    def run_yolo(self, img):
        """
        Chạy YOLO Classification trên ảnh.
        Model trả về xác suất từng class (probs), không phải bounding boxes.
        Trả về dict {class_name: confidence} cho các class có conf > 2% (hạ threshold để không bỏ sót).
        """
        results = self.model(img)[0]
        detections = {}

        # YOLO Classification: dùng results.probs
        if results.probs is not None:
            probs = results.probs.data.cpu().numpy()
            for cls_idx, conf in enumerate(probs):
                if cls_idx < len(self.classes) and float(conf) > 0.02:  # Hạ từ 0.05 → 0.02
                    detections[self.classes[cls_idx]] = float(conf)
        # Fallback cho detection model (nếu sau này đổi model)
        elif results.boxes is not None and results.boxes.data is not None:
            boxes = results.boxes.data.cpu().numpy()
            for box in boxes:
                x1, y1, x2, y2, conf, cls_id = box
                cls_idx = int(cls_id)
                if cls_idx < len(self.classes):
                    cls_name = self.classes[cls_idx]
                    if cls_name not in detections or conf > detections[cls_name]:
                        detections[cls_name] = float(conf)

        return detections

    def compare_and_grade(self, student_path, reference_path):
        """
        Nhận 2 đường dẫn ảnh, YOLO phân tích cả 2,
        so sánh tương đồng và trả về kết quả chấm điểm.
        """
        student_img_raw = cv2.imread(student_path)
        ref_img_raw = cv2.imread(reference_path)

        if student_img_raw is None:
            raise ValueError("Không thể đọc ảnh bài thi của sinh viên")
        if ref_img_raw is None:
            raise ValueError("Không thể đọc ảnh chuẩn của giáo viên")

        # Resize về 224x224 (chuẩn YOLO classification)
        student_img = cv2.resize(student_img_raw, (224, 224))
        ref_img = cv2.resize(ref_img_raw, (224, 224))

        # YOLO nhận diện loại biểu đồ
        student_dets = self.run_yolo(student_img)
        ref_dets = self.run_yolo(ref_img)

        print(f"[Grade] Student detections: {student_dets}")
        print(f"[Grade] Reference detections: {ref_dets}")

        # Chấm điểm tương đồng
        grading_result = self.calculate_similarity_score(
            student_dets, ref_dets,
            student_img_raw, ref_img_raw
        )

        return {
            'student_detections': student_dets,
            'reference_detections': ref_dets,
            'grading': grading_result
        }

    def calculate_similarity_score(self, student_dets, ref_dets, student_img, ref_img):
        """
        Chấm điểm NGHIÊM NGẶT:
          1. Loại biểu đồ KHÁC → 0 điểm toàn bộ (không cần so tiếp)
          2. Loại biểu đồ ĐÚNG → tiếp tục chấm nội dung:
             - So sánh cấu trúc (SSIM): đánh giá chu kỳ, hình dạng đường nét (40đ)
             - So sánh pixel chính xác (Template Matching): đánh giá số liệu (30đ)
             - So sánh phân bố màu (Histogram): đánh giá tổng thể (30đ)
        Tổng: 100đ nếu đúng hoàn toàn
        """
        scores = {'chart_type': 0, 'structure': 0, 'pixel_match': 0, 'color_distribution': 0}
        feedback = []
        breakdown_detail = {}

        # ── Bước 1: Kiểm tra loại biểu đồ ──────────────────────────────────
        student_top = max(student_dets, key=student_dets.get) if student_dets else None
        ref_top = max(ref_dets, key=ref_dets.get) if ref_dets else None

        breakdown_detail['components'] = {
            'student_top': student_top,
            'reference_top': ref_top,
            'student_conf': round(student_dets.get(student_top, 0) * 100, 1) if student_top else 0,
            'ref_conf': round(ref_dets.get(ref_top, 0) * 100, 1) if ref_top else 0,
        }

        # Nếu loại biểu đồ KHÁC → 0 điểm toàn bộ, dừng ngay
        if student_top and ref_top and student_top != ref_top:
            scores = {'chart_type': 0, 'structure': 0, 'pixel_match': 0, 'color_distribution': 0}
            breakdown_detail['type_matched'] = False
            feedback.append(
                f"❌ Loại biểu đồ KHÁC: sinh viên '{student_top}' ≠ chuẩn '{ref_top}' → 0 điểm."
            )
            return {
                'score': 0,
                'similarity': 0,
                'breakdown': scores,
                'breakdown_detail': breakdown_detail,
                'feedback': " | ".join(feedback),
                'max_score': 100
            }

        # Nếu không nhận diện được → cũng coi như sai
        if not student_top or not ref_top:
            feedback.append("❌ Không nhận diện được loại biểu đồ → 0 điểm.")
            return {
                'score': 0,
                'similarity': 0,
                'breakdown': scores,
                'breakdown_detail': breakdown_detail,
                'feedback': " | ".join(feedback),
                'max_score': 100
            }

        # ── Loại biểu đồ ĐÚNG → chấm chi tiết nội dung ─────────────────────
        breakdown_detail['type_matched'] = True
        feedback.append(f"✅ Loại biểu đồ: Khớp — '{student_top}'.")

        size = (256, 256)
        s_img = cv2.resize(student_img, size)
        r_img = cv2.resize(ref_img, size)
        s_gray = cv2.cvtColor(s_img, cv2.COLOR_BGR2GRAY)
        r_gray = cv2.cvtColor(r_img, cv2.COLOR_BGR2GRAY)

        # ── Tiêu chí 2: Cấu trúc SSIM (40đ) — chu kỳ, hình dạng ───────────
        W_STRUCT = 40
        try:
            ssim_val = self._compute_ssim(s_gray, r_gray)
            # Tuyến tính liên tục: [0.2, 1.0] → [0, 40]
            if ssim_val <= 0.2:
                struct_score = 0
            else:
                struct_score = min(W_STRUCT, round(W_STRUCT * (ssim_val - 0.2) / (1.0 - 0.2)))

            scores['structure'] = struct_score
            breakdown_detail['ssim'] = round(ssim_val * 100, 1)

            if ssim_val >= 0.85:
                feedback.append(f"✅ Cấu trúc (chu kỳ, hình dạng): Rất giống {ssim_val*100:.1f}%.")
            elif ssim_val >= 0.6:
                feedback.append(f"⚠️ Cấu trúc: Tương đối giống {ssim_val*100:.1f}% — chu kỳ/hình dạng có sai lệch.")
            elif ssim_val >= 0.3:
                feedback.append(f"⚠️ Cấu trúc: Khác biệt nhiều {ssim_val*100:.1f}% — chu kỳ/số liệu sai.")
            else:
                feedback.append(f"❌ Cấu trúc: Rất khác {ssim_val*100:.1f}% — sai chu kỳ hoặc dạng sóng.")
        except Exception as ex:
            print(f"[Grade] Lỗi SSIM: {ex}")
            feedback.append("⚠️ Không thể so sánh cấu trúc.")

        # ── Tiêu chí 3: Pixel matching (30đ) — số liệu chính xác ────────────
        W_PIXEL = 30
        try:
            # Template matching (normalized cross-correlation)
            result = cv2.matchTemplate(s_gray, r_gray, cv2.TM_CCOEFF_NORMED)
            # FIX: Lấy max value từ result matrix thay vì [0][0]
            ncc = float(np.nanmax(result)) if result.size > 0 else 0.0
            ncc = max(0.0, ncc)  # clamp to [0, 1]

            # FIX: Dùng Canny threshold động dựa trên median value
            # Thay vì cứng 50, 150
            v_student = np.median(s_gray)
            v_ref = np.median(r_gray)
            lower_student = int(max(0, (1.0 - 0.33) * v_student))
            upper_student = int(min(255, (1.0 + 0.33) * v_student))
            lower_ref = int(max(0, (1.0 - 0.33) * v_ref))
            upper_ref = int(min(255, (1.0 + 0.33) * v_ref))
            
            s_edges = cv2.Canny(s_gray, lower_student, upper_student)
            r_edges = cv2.Canny(r_gray, lower_ref, upper_ref)
            edge_diff = np.mean(np.abs(s_edges.astype(float) - r_edges.astype(float))) / 255.0
            edge_sim = max(0.0, 1.0 - edge_diff * 2)  # scale: nhạy hơn

            pixel_sim = ncc * 0.5 + edge_sim * 0.5

            if pixel_sim < 0.2:
                pixel_score = 0
            else:
                pixel_score = round(W_PIXEL * (pixel_sim - 0.2) / (1.0 - 0.2))

            scores['pixel_match'] = pixel_score
            breakdown_detail['ncc'] = round(ncc * 100, 1)
            breakdown_detail['edge_similarity'] = round(edge_sim * 100, 1)
            breakdown_detail['pixel_match_pct'] = round(pixel_sim * 100, 1)

            if pixel_sim >= 0.85:
                feedback.append(f"✅ Số liệu: Rất chính xác {pixel_sim*100:.1f}%.")
            elif pixel_sim >= 0.5:
                feedback.append(f"⚠️ Số liệu: Gần đúng {pixel_sim*100:.1f}% — có sai lệch giá trị.")
            else:
                feedback.append(f"❌ Số liệu: Sai nhiều {pixel_sim*100:.1f}%.")
        except Exception as ex:
            print(f"[Grade] Lỗi pixel matching: {ex}")
            feedback.append("⚠️ Không thể so sánh số liệu.")

        # ── Tiêu chí 4: Phân bố màu Histogram (30đ) — tổng thể ─────────────
        W_HIST = 30
        try:
            sim_vals = []
            for ch in range(3):
                s_h = cv2.calcHist([s_img], [ch], None, [64], [0, 256])
                r_h = cv2.calcHist([r_img], [ch], None, [64], [0, 256])
                cv2.normalize(s_h, s_h)
                cv2.normalize(r_h, r_h)
                sim_vals.append(max(0.0, float(cv2.compareHist(s_h, r_h, cv2.HISTCMP_CORREL))))

            avg_hist = float(np.mean(sim_vals))
            if avg_hist < 0.3:
                hist_score = 0
            else:
                hist_score = round(W_HIST * (avg_hist - 0.3) / (1.0 - 0.3))

            scores['color_distribution'] = hist_score
            breakdown_detail['histogram_similarity'] = round(avg_hist * 100, 1)

            if avg_hist >= 0.85:
                feedback.append(f"✅ Phân bố màu: Rất giống {avg_hist*100:.1f}%.")
            elif avg_hist >= 0.5:
                feedback.append(f"⚠️ Phân bố màu: Khác biệt {avg_hist*100:.1f}%.")
            else:
                feedback.append(f"❌ Phân bố màu: Rất khác {avg_hist*100:.1f}%.")
        except Exception as ex:
            print(f"[Grade] Lỗi histogram: {ex}")
            feedback.append("⚠️ Không thể so sánh phân bố màu.")

        total_score = sum(scores.values())
        return {
            'score': total_score,
            'similarity': total_score,
            'breakdown': scores,
            'breakdown_detail': breakdown_detail,
            'feedback': " | ".join(feedback),
            'max_score': 100
        }

    def _compute_ssim(self, img1, img2):
        """
        Tính SSIM (Structural Similarity Index) giữa 2 ảnh grayscale.
        Không cần scikit-image, tự implement theo công thức gốc.
        """
        C1 = (0.01 * 255) ** 2
        C2 = (0.03 * 255) ** 2

        img1 = img1.astype(np.float64)
        img2 = img2.astype(np.float64)

        mu1 = cv2.GaussianBlur(img1, (11, 11), 1.5)
        mu2 = cv2.GaussianBlur(img2, (11, 11), 1.5)

        mu1_sq = mu1 ** 2
        mu2_sq = mu2 ** 2
        mu1_mu2 = mu1 * mu2

        sigma1_sq = cv2.GaussianBlur(img1 ** 2, (11, 11), 1.5) - mu1_sq
        sigma2_sq = cv2.GaussianBlur(img2 ** 2, (11, 11), 1.5) - mu2_sq
        sigma12 = cv2.GaussianBlur(img1 * img2, (11, 11), 1.5) - mu1_mu2

        ssim_map = ((2 * mu1_mu2 + C1) * (2 * sigma12 + C2)) / \
                   ((mu1_sq + mu2_sq + C1) * (sigma1_sq + sigma2_sq + C2))

        return float(np.mean(ssim_map))

    # ─────────────────────────────────────────────────────────────────────────
    # HELPER METHODS
    # ─────────────────────────────────────────────────────────────────────────

    def preprocess_image(self, image_path):
        """Đọc và tiền xử lý ảnh từ đường dẫn."""
        if isinstance(image_path, str):
            img = cv2.imread(image_path)
        else:
            img = image_path
        if img is None:
            return None
        return cv2.resize(img, (224, 224))

    def map_linear(self, val, in_min, in_max, out_min, out_max):
        """Ánh xạ tuyến tính một giá trị từ khoảng này sang khoảng khác."""
        if in_max == in_min:
            return out_min
        return (val - in_min) * (out_max - out_min) / (in_max - in_min) + out_min

    def calculate_thd(self, peaks):
        """Tính toán độ méo hài tổng (THD)."""
        if len(peaks) < 2:
            return 0.0
        fundamental_amp = 10 ** (peaks[0]['amplitude'] / 20)
        harmonics_sq = sum([(10 ** (p['amplitude'] / 20)) ** 2 for p in peaks[1:]])
        thd = (np.sqrt(harmonics_sq) / fundamental_amp) * 100
        return round(float(thd), 2)

    def calculate_snr(self, img_crop):
        """Ước lượng tỉ lệ tín hiệu trên nhiễu (SNR)."""
        gray = cv2.cvtColor(img_crop, cv2.COLOR_BGR2GRAY)
        mean_signal = np.mean(gray)
        std_noise = np.std(gray)
        if std_noise == 0:
            return 100.0
        return round(float(20 * np.log10(mean_signal / std_noise)), 2)

    # ─────────────────────────────────────────────────────────────────────────
    # ANTI-CHEATING: Phát hiện ảnh trùng lặp / copy
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def compute_file_hash(file_path):
        """
        Tính MD5 hash của file gốc (byte-level).
        2 file giống hệt byte-by-byte sẽ có cùng hash.
        """
        h = hashlib.md5()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def compute_phash(image_path, hash_size=16):
        """
        Tính Perceptual Hash (pHash) của ảnh.
        Phát hiện ảnh giống nhau về mặt nội dung (kể cả resize, nén, crop nhẹ).
        Trả về chuỗi hex.
        """
        img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            return None
        # Resize nhỏ + DCT
        resized = cv2.resize(img, (hash_size * 4, hash_size * 4), interpolation=cv2.INTER_AREA)
        resized = np.float32(resized)
        dct = cv2.dct(resized)
        # Lấy top-left block (low frequency)
        dct_low = dct[:hash_size, :hash_size]
        # Median threshold
        median = np.median(dct_low)
        bits = (dct_low > median).flatten()
        # Convert to hex string
        hash_int = 0
        for bit in bits:
            hash_int = (hash_int << 1) | int(bit)
        hex_len = (hash_size * hash_size) // 4
        return format(hash_int, f'0{hex_len}x')

    @staticmethod
    def hamming_distance(hash1, hash2):
        """
        Tính khoảng cách Hamming giữa 2 pHash (số bit khác nhau).
        Càng nhỏ = càng giống. 0 = giống hệt.
        """
        if not hash1 or not hash2 or len(hash1) != len(hash2):
            return float('inf')
        val1 = int(hash1, 16)
        val2 = int(hash2, 16)
        xor = val1 ^ val2
        return bin(xor).count('1')

    def check_duplicate(self, image_path, existing_hashes, threshold=10):
        """
        Kiểm tra ảnh có trùng lặp với các ảnh đã nộp không.

        Args:
            image_path: Đường dẫn ảnh cần kiểm tra
            existing_hashes: List[dict] — [{"submission_id": ..., "student_id": ..., "file_hash": ..., "phash": ...}]
            threshold: Ngưỡng Hamming distance (mặc định 10 — ảnh rất giống)

        Returns:
            dict với:
              - is_duplicate: bool
              - duplicate_type: "exact" | "similar" | None
              - matched_submissions: list các bài nộp trùng
              - file_hash: MD5 hash của file
              - phash: Perceptual hash của ảnh
        """
        file_hash = self.compute_file_hash(image_path)
        phash = self.compute_phash(image_path)

        result = {
            'is_duplicate': False,
            'duplicate_type': None,
            'matched_submissions': [],
            'file_hash': file_hash,
            'phash': phash,
            'similarity_scores': []
        }

        for existing in existing_hashes:
            # Kiểm tra trùng chính xác (byte-level)
            if existing.get('file_hash') == file_hash:
                result['is_duplicate'] = True
                result['duplicate_type'] = 'exact'
                result['matched_submissions'].append({
                    'submission_id': existing.get('submission_id', ''),
                    'student_id': existing.get('student_id', ''),
                    'match_type': 'exact',
                    'similarity': 100.0
                })
                continue

            # Kiểm tra tương tự (perceptual hash)
            existing_phash = existing.get('phash')
            if phash and existing_phash:
                distance = self.hamming_distance(phash, existing_phash)
                total_bits = len(phash) * 4  # mỗi hex char = 4 bits
                similarity = round((1 - distance / total_bits) * 100, 1)

                if distance <= threshold:
                    result['is_duplicate'] = True
                    if result['duplicate_type'] != 'exact':
                        result['duplicate_type'] = 'similar'
                    result['matched_submissions'].append({
                        'submission_id': existing.get('submission_id', ''),
                        'student_id': existing.get('student_id', ''),
                        'match_type': 'similar',
                        'hamming_distance': distance,
                        'similarity': similarity
                    })
                result['similarity_scores'].append({
                    'student_id': existing.get('student_id', ''),
                    'similarity': similarity
                })

        return result

    def compute_image_fingerprint(self, image_path):
        """
        Tính toán fingerprint tổng hợp cho ảnh (dùng để lưu Firestore).
        Trả về dict gồm file_hash + phash.
        """
        return {
            'file_hash': self.compute_file_hash(image_path),
            'phash': self.compute_phash(image_path)
        }
