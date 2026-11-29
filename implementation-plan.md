# Kế hoạch: tách semantic intent khỏi execution routing

## Context

Hiện tại `AgentOrchestrator` gọi trực tiếp `UIPlanner.classify_intent()`, còn `UIPlanner` dùng keyword để quyết định intent trước khi gọi model. Repository đã có `intent_classifier.py`, nhưng classifier chưa được nối vào orchestrator. Vì vậy các câu tự nhiên như “thêm table sau #work” có thể bị route thành `generate_new`; khi provider lỗi, deterministic fallback lại sinh một trang mới thay vì chỉnh canvas hiện có. Mục tiêu là để AI hiểu mục đích trong taxonomy gọn, còn Harness quyết định hành động được phép thực thi. Canvas state chỉ là điều kiện thực thi edit, không quyết định intent.

## Taxonomy và hợp đồng classifier

Giữ taxonomy mở theo mục đích, không liệt kê mọi câu người dùng:

- `chat_inquiry`: hỏi đáp, tư vấn, giải thích, chào hỏi.
- `generate_new`: yêu cầu tạo UI/sản phẩm mới.
- `edit_section`: chỉnh nội dung/cấu trúc UI hiện tại.
- `change_theme`: đổi màu, font, phong cách hoặc theme.
- `ambiguous`: chưa đủ thông tin để thực thi an toàn.

Classifier trả cấu trúc gồm `intent`, `confidence`, `has_explicit_ui_deliverable`, `target`, `needs_clarification`, `reason`. `target` là dữ liệu mô tả, không phải danh sách intent mới. Output phải được parse/validate; intent lạ, confidence lỗi hoặc JSON lỗi chuyển thành quyết định ambiguous an toàn, không tự chuyển sang generate.

## Files và thay đổi

### 1. Hoàn thiện intent classifier

Sửa [backend/app/agent/intent_classifier.py](backend/app/agent/intent_classifier.py):

- Giữ taxonomy gọn ở trên và đổi system prompt để classifier hiểu toàn bộ câu, không dựa vào keyword đơn lẻ.
- Thêm `needs_clarification` vào `IntentDecision` và schema parse.
- Gửi conversation context và canvas summary tách biệt trong payload: `conversation_context` và `canvas_state`; không gộp hai khái niệm thành một biến ngữ nghĩa.
- Có thể giữ `target` dạng mô tả mở hoặc enum tối thiểu, nhưng target không được làm classifier reject các cách diễn đạt tự nhiên hợp lệ.
- Khi không có API key hoặc classifier lỗi, fallback offline phải bảo thủ: câu hỏi/chào hỏi là chat; yêu cầu chỉnh sửa là edit; chỉ generate khi có yêu cầu tạo UI rõ ràng; không đủ dữ kiện là ambiguous.
- `resolve_action()` là policy deterministic của Harness, không phải quyết định của model. Với `generate_new` cần `has_explicit_ui_deliverable`; edit/theme không có surface thì `ask_for_surface`; ambiguous hoặc confidence thấp thì `clarify`.

### 2. Nối classifier vào orchestrator

Sửa [backend/app/agent/harness/orchestrator.py](backend/app/agent/harness/orchestrator.py):

- Gọi `IntentClassifier.classify()` trước khi chọn execution branch, thay cho `UIPlanner.classify_intent()` trực tiếp.
- Gọi `resolve_action(decision, bool(current_surface_id))` và log cả intent, confidence, action, reason để chẩn đoán route.
- Context canvas tiếp tục được truyền riêng cho UI engine; thêm context hội thoại nếu API hiện có hỗ trợ, nhưng không dùng canvas existence để đổi chat thành generate.
- Route cứng trong Harness:
  - `chat` → chỉ `_handle_conversation()`, tuyệt đối không gọi `A2UIGenerator` và không phát A2UI.
  - `generate` → gọi UI engine với `generate_new`.
  - `edit` → gọi UI engine với `edit_section`.
  - `change_theme` → gọi UI engine với `change_theme`.
  - `ask_for_surface`/`clarify` → trả text clarification, không gọi provider UI.
- Giữ SSE console/steps tương thích, nhưng không dùng message “Intent” đơn độc; hiển thị intent + action/confidence để phân biệt classifier và Harness.
- Khi edit/theme provider thất bại, không fallback sang `createSurface`; giữ canvas và trả lỗi/clarification an toàn. Chỉ cho phép deterministic `generate_new` fallback khi action thực sự là generate.
- Không thay đổi single-pass behavior đã triển khai trong OpenRouter adapter.

### 3. Tách prompt theo action

Sửa prompt builder liên quan trong [backend/app/agent/prompts/](backend/app/agent/prompts/) và [backend/app/agent/model_adapters/openrouter_adapter.py](backend/app/agent/model_adapters/openrouter_adapter.py) nếu cần:

- `generate_new`: yêu cầu `createSurface` đầy đủ.
- `edit_section`: yêu cầu `updateComponents`, giữ surface/node ids hiện có, không tạo trang mới.
- `change_theme`: yêu cầu delta theme hợp lệ.
- `chat_inquiry`: chỉ text JSON, không A2UI (đã có nền tảng này, giữ nguyên).
- `ambiguous`: không gọi UI model; Harness hỏi lại.

### 4. Giữ UIPlanner ở vai trò phụ trợ

Sửa [backend/app/agent/planners/ui_planner.py](backend/app/agent/planners/ui_planner.py):

- Không để `UIPlanner.classify_intent()` là nguồn route chính.
- Có thể giữ API tương thích cho caller cũ, nhưng chuyển nó thành conservative offline helper hoặc delegate sang fallback classifier.
- Xóa logic nguy hiểm kiểu “không có canvas thì generate”; canvas chỉ ảnh hưởng policy khả năng edit.
- Giữ các hàm tạo generation/edit/theme plan nếu orchestrator còn dùng.

### 5. Test

Cập nhật [tests/backend/test_phase3_harness.py](tests/backend/test_phase3_harness.py) và [tests/backend/test_intent_classifier.py](tests/backend/test_intent_classifier.py):

- Test greetings, câu hỏi giải thích, tư vấn layout → `chat_inquiry`, không tạo A2UI.
- Test yêu cầu tạo website rõ ràng → `generate_new` và `generate`.
- Test “thêm table sau #work” với surface hiện tại → `edit_section`, `edit`, prompt edit; không `createSurface`.
- Test change màu/font → `change_theme` khi có surface; không có surface → `ask_for_surface`.
- Test “làm nó giống cái kia” → `ambiguous`/`clarify`.
- Test ngoài phạm vi → không tự generate, trả chat/clarification phù hợp.
- Test invalid classifier JSON, intent lạ, confidence thấp và classifier timeout → safe ambiguous/chat fallback.
- Test Harness không gọi `A2UIGenerator` cho chat/clarify.
- Test edit provider failure giữ nguyên canvas và không dùng deterministic new-page fallback.
- Cập nhật các test cũ đang kỳ vọng keyword classifier hoặc intent cố định.

## Luồng sau thay đổi

```text
user prompt
  -> IntentClassifier(prompt + conversation context + canvas state)
  -> IntentDecision
  -> resolve_action() trong Harness
  -> chat / clarification / UI generation / UI edit / theme update
  -> single-pass provider
  -> normalize + sanitize + validate
  -> SSE text hoặc A2UI
```

## Verification

1. Chạy toàn bộ test backend intent/harness.
2. Kiểm tra bằng fake adapter rằng chat và ambiguous không tạo task `A2UIGenerator`.
3. Kiểm tra request “thêm table sau #work” tạo `updateComponents`, không `createSurface`.
4. Kiểm tra provider lỗi trong edit không thay thế surface hiện tại.
5. Chạy benchmark riêng để đo classifier overhead và provider latency; tách rõ thời gian classifier với `first_a2ui_ms`.
6. Nếu smoke test cần server, dừng API/frontend ngay sau kiểm tra và xác nhận port `8000`/`5173` trống theo CLAUDE.md.
