FROM golang:1.27-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /mailer .

# Only certificates and the program: no shell, no root.
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /mailer /mailer
ENTRYPOINT ["/mailer"]
