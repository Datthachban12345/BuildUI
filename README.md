# BuildUI

BuildUI là một monorepo tạo website bằng AI theo hướng **A2UI-first**. Người dùng gửi yêu cầu bằng ngôn ngữ tự nhiên, backend điều phối model và kiểm tra output A2UI, còn frontend render thành website tương tác trong workspace với preview, component selection và property inspector.

## Tính năng chính

- Sinh landing page, portfolio, product page và các website nhiều section từ prompt.
- Render preview tương tác thay vì chỉ sinh ảnh mockup hoặc source code.
- Stream UI từ FastAPI backend tới React frontend qua SSE.
- Chọn component trên preview và chỉnh thuộc tính trực tiếp.
- Nhập dữ liệu để hiển thị trong UI và cập nhật từng phần theo A2UI.
- Tách model adapter, validator, runtime và component catalog để giới hạn output được phép render.

## Kiến trúc

```text
React + TypeScript workspace
  ├─ Prompt chat
  ├─ Live preview / A2UI runtime
  ├─ Component selection
  └─ Property inspector
              │ HTTPS / SSE
              ▼
FastAPI agent harness
  ├─ Model adapter
  ├─ Intent / task routing
  ├─ Context builder và planner
  ├─ A2UI generator
  ├─ Validator
  └─ Stream / persistence boundary
              │ A2UI messages
              ▼
Component catalog và renderer
```

Backend không gửi HTML/JavaScript tùy ý để trình duyệt thực thi. Model trả về dữ liệu theo hợp đồng A2UI; validator kiểm tra dữ liệu trước khi frontend runtime render bằng các component đã đăng ký.

## Layout dashboard và catalog A2UI

Catalog dùng chung tại `shared/a2ui-catalog.json` để backend validator, prompt
và TypeScript renderer đối chiếu cùng một danh sách component. Planner chỉ đưa
ra hierarchy app-shell cho dashboard; các loại trang khác vẫn được chọn cấu
trúc theo yêu cầu thay vì bị ép vào một template.

Dashboard có thể dùng `Row`, `Column`, `Grid`, `Chart`, `Progress` và `Avatar`.
`Chart` vẽ SVG trực tiếp, nhận mảng dữ liệu từ `createSurface.dataModel`, đồng
thời validator xác nhận `dataPath`, `labelKey` và các giá trị số. Nếu prompt
yêu cầu biểu đồ nhưng lần sinh đầu bỏ sót, agent thực hiện tối đa một lượt sửa
có mục tiêu; output vẫn được kiểm tra composition và có thể phát cảnh báo nếu
yêu cầu chưa được đáp ứng. Action `scroll_to` và `navigate` được xử lý trong
workspace; action cần backend/ứng dụng chủ quản có thể nối qua `onSurfaceAction`.

## Cấu trúc repository

```text
buildUI/
├── backend/                 # FastAPI agent harness
├── frontend/                # React + Vite + TypeScript studio
├── tests/                   # Backend và integration tests
├── docs/                    # Tài liệu kỹ thuật, kế hoạch và hướng dẫn vận hành
│   ├── plans/
│   ├── CLAUDE.md
│   ├── README.md
│   ├── ai-website-generation-agent-guide.txt
│   └── ai-website-generation-agent-technical-guide.docx
├── CLAUDE.md                # Rule làm việc bắt buộc cho Claude Code trong repo
├── package.json              # Lệnh dev, build và test ở root
└── README.md
```

## Yêu cầu môi trường

- Python và pip cho backend.
- Node.js và pnpm cho frontend.
- Biến môi trường backend: xem [backend/.env.example](backend/.env.example).

## Cài đặt

### Backend

```bash
pip install -r backend/requirements.txt
```

### Frontend

```bash
pnpm --dir frontend install
```

## Chạy kiểm thử và build

```bash
# Backend tests
pnpm run test:backend

# Frontend TypeScript/Vite build
pnpm run test:frontend

# Tất cả kiểm thử hiện có
pnpm test

# Install Chromium once, then run browser end-to-end tests
pnpm --dir frontend test:e2e:install
pnpm run test:e2e

# Run app and one benchmark sample from a single command
npm run dev

# Optionally run the standalone benchmark against an already-running backend
pnpm run benchmark:agent
```

The E2E suite launches deterministic backend and frontend servers and stops them
when the run finishes. Run the agent benchmark while the backend is available;
it uses the configured provider. Deterministic offline runs report token usage
as unavailable because no model tokens are consumed or returned. Remote model
requests do not set an output token cap; token usage is measured only.
`npm run dev` starts the backend and frontend, runs one benchmark sample in the
same terminal, then leaves the app running. Benchmark results appear under the
`[BENCH]` prefix; provider usage is reported when available. Press Ctrl+C to
stop both servers.

### Chọn nhà cung cấp model

Trong `backend/.env`, chọn một giá trị cho `LLM_PROVIDER`:

```dotenv
LLM_PROVIDER=gemini       # GEMINI_API_KEY
# LLM_PROVIDER=openrouter # OPENROUTER_API_KEY
# LLM_PROVIDER=openai     # OPENAI_API_KEY (ChatGPT API; `chatgpt` is an alias)
```

Sau khi đổi provider, khởi động lại backend. `LLM_PROVIDER=auto` tự chọn key
đầu tiên theo thứ tự OpenRouter, Gemini, OpenAI; chọn tên tường minh để đổi qua
lại khi có nhiều key. Model có thể thay bằng `GEMINI_MODEL`, `OPENROUTER_MODEL`
hoặc `OPENAI_MODEL`. Key ChatGPT Plus/Pro không thay thế `OPENAI_API_KEY`; API
được tính phí riêng qua OpenAI.

## Chạy ứng dụng

Từ thư mục root, chạy một lệnh duy nhất để khởi động cả backend FastAPI và frontend Vite:

```bash
npm run dev
```

Sau khi chạy thành công:

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000
- Swagger API docs: http://localhost:8000/docs

Nhấn `Ctrl+C` để dừng cả hai server. Chỉ khởi động server khi cần phát triển hoặc kiểm thử; sau smoke test phải dừng process ngay. Quy tắc đầy đủ nằm trong [CLAUDE.md](CLAUDE.md) và [docs/CLAUDE.md](docs/CLAUDE.md).

## Tài liệu

- [Mục lục tài liệu](docs/README.md)
- [Deploy backend lên Render và frontend lên Vercel](docs/deployment-render-vercel.md)
- [Hướng dẫn kỹ thuật đầy đủ](docs/ai-website-generation-agent-guide.txt)
- [Bản DOCX của hướng dẫn kỹ thuật](docs/ai-website-generation-agent-technical-guide.docx)
- [Kế hoạch triển khai](docs/plans/implementation-plan.md)
- [Quy tắc làm việc trong repository](CLAUDE.md)

## Trạng thái kiến trúc

A2UI là hợp đồng trung tâm giữa agent và giao diện. Astryx/component catalog là lớp adapter phía renderer; tên component, props và package cụ thể phải được đối chiếu với implementation thực tế trong repository, không nên suy đoán từ tài liệu khái niệm.
