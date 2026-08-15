order-service 最小复现工程（片段）

src/main/java/com/example/order/
├── PaymentService.java      # 更新订单状态处对 status 做 String 拼接（第 42-45 行）
├── OrderController.java     # 支付回调入口
├── PaymentStatus.java       # 新枚举：PAID / PROCESSING / FAILED / REFUNDED
└── PaymentGateway.java      # 支付网关回调

下游消费方（契约未同步，共 17 处调用）：
- payment-service / BillingService.java    # 账单金额计算消费状态
- billing-service / InvoiceService.java
- 其余 15 处分布在 api-gateway / report-service / admin-console

关键文件内容（摘录）：

--- PaymentService.java (order-service) ---
public void updateOrderStatus(String orderId, Order order) {
    // BUG: 枚举型 status 被 toString() 转成 String 传给下游，与枚举契约不一致
    String status = order.getStatus().toString();          // line 42
    downstreamClient.notifyStatus(orderId, status);        // line 43
}
