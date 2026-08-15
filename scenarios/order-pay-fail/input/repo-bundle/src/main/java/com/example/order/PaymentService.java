package com.example.order;

/**
 * 订单状态更新服务。
 * BUG: 枚举型 status 被 toString() 转成 String 传给下游，与枚举契约不一致，
 * 且转换失败时未捕获异常，导致 NPE 中断状态写入。
 */
public class PaymentService {

    public void updateOrderStatus(String orderId, Order order) {
        // line 42: 枚举型 status 被 toString() 转成 String
        String status = order.getStatus().toString();          // line 42
        // line 43: 传给下游（billing-service 等消费字符串契约）
        downstreamClient.notifyStatus(orderId, status);        // line 43
        // line 44-45: 转换回枚举失败 → valueOf 抛 IllegalStateException → 未捕获 → NPE
        PaymentStatus ps = PaymentStatus.from(status);          // line 44
        order.setStatus(ps);                                    // line 45
    }
}
