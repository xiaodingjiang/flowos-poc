package com.example.order;

/**
 * 订单状态枚举（一次灰度发布把订单状态字段类型从 String 改为枚举）。
 * 契约注意：下游消费方按字符串值（PAID/PROCESSING/FAILED/REFUNDED）消费，
 * 若上游写入的字符串不在本枚举常量中，valueOf 将抛 IllegalStateException。
 */
public enum PaymentStatus {
    PAID,
    PROCESSING,
    FAILED,
    REFUNDED;

    public static PaymentStatus from(String value) {
        // line 30: No enum constant ... PaymentStatus.from(String) for value: "PROCESSING"
        return valueOf(value);
    }
}
