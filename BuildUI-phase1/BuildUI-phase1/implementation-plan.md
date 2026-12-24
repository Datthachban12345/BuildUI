# Kế hoạch: chuyển sang một lượt agent tự quyết định

## Context

Cách triển khai hiện tại tách một lượt `IntentClassifier` ra trước UI generator và còn có các fallback keyword/regex trong `UIPlanner` và deterministic generator. Điều này làm agent hiểu prompt theo những nhãn hẹp, rồi khi provider lỗi lại tự đoán domain bằng danh sách từ khóa. Đó không phải hành vi người dùng yêu cầu: agent phải đọc toàn bộ brief và tự quyết định nên tạo trang mới, sửa trang hiện tại, đổi theme hay trả lời.

Mục tiêu mới: **không dùng intent classifier, keyword list hoặc regex để quyết định semantic action/domain**. Một lượt model nhận prompt + canvas context, tự chọn loại phản hồi và trả đúng một envelope. Code chỉ làm execution policy an toàn: parse, sanitize, validate catalog/A2UI, giữ nguyên canvas khi delta không hợp lệ và không tự sinh template commerce/dashboard bằng keyword.

Regex/chuỗi cố định chỉ được phép còn ở lớp kỹ thuật không mang nghĩa semantic (parse stream JSON, security scan, định dạng dữ liệu); không được dùng để suy ra loại website hay section cần tạo.

## Kiến trúc đích

```text
prompt + optional canvas summary
              ↓
       one AgentAdapter turn
              ↓
  one response envelope chosen by the model
   ├─ createSurface       → new page
   ├─ updateComponents    → edit existing page
   ├─ updateDataModel     → theme/data update
   └─ answer/text         → inquiry or clarification
              ↓
 sanitize → A2UI validator → safe execution/SSE
```

Model prompt phải yêu cầu model đọc toàn bộ request, giữ ngôn ngữ/nội dung/feature của brief, tự phân biệt create/edit/theme/question, và chọn envelope phù hợp. Nếu canvas không tồn tại, model không được trả delta cập nhật; trả lời yêu cầu tạo/mở canvas hoặc tạo surface mới tùy nội dung người dùng.

## Files và thay đổi

### 1. Bỏ semantic classifier và keyword routing

Sửa [backend/app/agent/harness/orchestrator.py](backend/app/agent/harness/orchestrator.py), [backend/app/agent/model_adapters/base.py](backend/app/agent/model_adapters/base.py), [backend/app/agent/model_adapters/openrouter_adapter.py](backend/app/agent/model_adapters/openrouter_adapter.py):

- Đổi adapter boundary từ `handle(intent, prompt, ...)` thành một lượt `handle(prompt, context, ...)` trả `LLMResult` có `a2ui` hoặc `text`; không truyền nhãn intent từ caller.
- Orchestrator gọi adapter đúng một lần cho mọi request, không gọi `IntentClassifier`, `resolve_action`, hay nhánh keyword.
- Xác định execution từ envelope model đã chọn: `createSurface`, `updateComponents`, `updateDataModel` hoặc text answer. Đây là dispatch theo schema, không phải phân loại semantic bằng code.
- Giữ SSE console/metrics/live assembly; thay log `Intent: ...` bằng provider/operation được parse từ kết quả, không giả vờ đó là suy luận của code.
- Nếu model trả `updateComponents` khi chưa có surface, không áp dụng và trả clarification an toàn. Nếu model trả createSurface thì tạo surface; nếu text thì chỉ trả text.
- Không để fallback deterministic tự chọn commerce/dashboard/landing bằng keyword. Khi provider không khả dụng, fallback chỉ trả thông báo offline/clarification hoặc dữ liệu fixture được gọi tường minh bởi test, không tự dựng template theo semantic prompt.

Có thể giữ `intent_classifier.py` và API cũ tạm thời chỉ khi còn caller ngoài luồng chính; nếu grep cho thấy không còn caller, xóa module và toàn bộ test/benchmark đo intent. Không giữ “fallback intent” trá hình dưới tên khác.

### 2. Viết lại prompt model theo operation envelope

Sửa [backend/app/agent/prompts/apple_designer.py](backend/app/agent/prompts/apple_designer.py):

- Thay các builder phụ thuộc `generate_new/edit_section/change_theme/chat_inquiry` bằng một system/user prompt thống nhất.
- Hợp đồng output: chỉ một JSON object; UI là một A2UI v1.0 action hợp lệ, inquiry/clarification là một object text-only được adapter chuyển thành `LLMResult.text`.
- Đưa canvas summary (surface id, component ids, shallow props/children) vào prompt như context dữ liệu, không dùng nó để tự đổi nghĩa câu người dùng.
- Yêu cầu model tự bảo toàn toàn bộ brief: với commerce phải tự sinh đủ search/cart/categories/products/prices/promotions/reviews/footer nếu người dùng yêu cầu; với domain khác không ép commerce sections.
- Giữ catalog, spacing, responsive, image, action allowlist và data-to-UI contract; đây là constraint renderer/validator, không phải keyword classifier.

### 3. Dọn deterministic generator và hoàn tác thay đổi keyword vừa thêm

Sửa [backend/app/agent/generators/deterministic_payloads.py](backend/app/agent/generators/deterministic_payloads.py), [backend/app/agent/generators/deterministic_adapter.py](backend/app/agent/model_adapters/deterministic_adapter.py):

- Xóa `_COMMERCE_SIGNALS`, `_is_commerce_prompt` và toàn bộ router semantic mới thêm; không thay bằng tuple keyword/regex khác.
- Hoàn tác phần storefront cứng vừa thêm trong session; không tạo commerce template bằng code.
- Có thể giữ các generator/fixture deterministic cho fixture tests hoặc legacy API nếu chúng được gọi explicit bởi tên fixture; không dùng chúng làm fallback đoán ý người dùng.
- Khi OpenRouter lỗi hoặc thiếu key trong luồng production, trả kết quả text rõ ràng rằng model không khả dụng và giữ canvas; không sinh generic site/storefront “đoán hộ”.

### 4. Giữ validator nhưng bỏ semantic quality gate dựa trên keyword

Sửa [backend/app/agent/validators/design_validator.py](backend/app/agent/validators/design_validator.py) nếu cần:

- Giữ kiểm tra schema, catalog, dangerous content, quota, parent/child, actions và composition chung.
- Không mở rộng hay thêm `_COMMERCE_TERMS`/keyword để đo domain. Feature completeness của một brief do model prompt và test case kiểm tra; validator chỉ kiểm tra cấu trúc/action/data contract có thể xác minh mà không hiểu semantic bằng từ khóa.
- Nếu quality validator hiện có nhánh domain keyword bắt buộc, thay bằng checks trên metadata/operation do model trả hoặc bỏ nhánh semantic đó; không làm validator tự biến output thành template.

### 5. Cập nhật test theo agent decision, không còn intent benchmark

Sửa [tests/backend/test_intent_classifier.py](tests/backend/test_intent_classifier.py), [tests/backend/test_phase3_harness.py](tests/backend/test_phase3_harness.py), [tests/backend/intent_accuracy.py](tests/backend/intent_accuracy.py):

- Xóa/đổi các test yêu cầu `_fallback`, `IntentDecision`, `resolve_action`, `UIPlanner.classify_intent` và bảng expected intent.
- Thêm fake provider tests chứng minh một prompt commerce tự nhiên được gửi nguyên vẹn cùng canvas context và model response `createSurface` được áp dụng; không có classifier request thứ hai.
- Thêm tests cho model tự trả `updateComponents`, `updateDataModel` và text; orchestrator dispatch đúng envelope.
- Test safety: invalid JSON, nhiều action keys, unsupported catalog/action, update khi không có canvas, dangerous content → giữ canvas/clarification, không fallback template.
- Giữ fixture/validator tests A2UI và Live Assembly; chuyển `intent_accuracy.py` thành benchmark một lượt agent/output contract nếu còn cần, hoặc xóa khỏi CI nếu không còn mục tiêu đo intent.
- Test đúng prompt người dùng trong log bằng fake model output có storefront đầy đủ; assertion kiểm tra output được giữ nguyên feature, không kiểm tra code keyword.

### 6. Frontend chỉ giữ execution contract

Không sửa frontend nếu không cần. Các file [frontend/src/a2ui/runtime/a2ui-runtime.ts](frontend/src/a2ui/runtime/a2ui-runtime.ts), [frontend/src/catalog/adapters/astryx-adapter-view.tsx](frontend/src/catalog/adapters/astryx-adapter-view.tsx), [frontend/src/workspace/workspace-view.tsx](frontend/src/workspace/workspace-view.tsx) tiếp tục render/apply A2UI và action allowlist. Chỉ bổ sung host behavior nếu test cho thấy model trả action hợp lệ nhưng renderer thiếu xử lý; không thêm semantic keyword hoặc `add_to_cart` ngoài catalog contract.

## Verification

1. `grep`/Grep toàn repo để chắc luồng production không còn `IntentClassifier`, `resolve_action`, `UIPlanner.classify_intent`, `_COMMERCE_SIGNALS` hoặc semantic keyword router.
2. Chạy backend tests: `python -m pytest tests/backend -q`.
3. Chạy frontend build: `pnpm --prefix frontend build`.
4. Chạy E2E nếu môi trường đã có browser: `pnpm --prefix frontend test:e2e`.
5. Kiểm tra fake-provider integration cho đúng một request model, đúng operation envelope và không có deterministic template fallback.
6. Nếu smoke test cần server, dừng ngay sau bước kiểm tra, xác nhận `netstat -ano | grep -E ":8000|:5173"` không còn listener và dừng task nền theo [CLAUDE.md](CLAUDE.md).
7. Kiểm tra diff để chỉ hoàn tác phần storefront/keyword do session này thêm, không ghi đè các thay đổi người dùng đã có từ trước.
